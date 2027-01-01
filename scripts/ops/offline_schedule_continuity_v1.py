"""Explicit offline Schedule coordination. No daemon, generated approval or signing keys."""

from contextlib import closing
from dataclasses import dataclass
import os
from pathlib import Path
import sqlite3
from typing import Protocol

from scripts.ops import offline_schedule_history_v1 as history
from scripts.ops import offline_schedule_requests_v1 as dispatch
from scripts.ops import offline_schedule_storage_v1 as storage
from scripts.ops import offline_schedule_readiness_v1 as ready
from scripts.ops import offline_schedule_qualification_v1 as qualification


class PinKeeper(Protocol):
    """External owner. No overwrite, no local fallback on outage or conflict."""

    def keep(self, address: str, digest: str) -> None: ...

    def lookup(self, address: str) -> str | None: ...

    def original(self, digest: str) -> dict: ...


s, h, watch, supply, study = ready.s, ready.h, ready.watch, ready.supply, ready.study
check, read, now, NS = ready.check, ready.read, watch._now, ready.NS
signals = supply.signals
_identity = supply.custody._identity
_VERSION = "s4.schedule.continuity.v1"
_CLOSURE = "VERIFIED_DEFERRED_DAYS_V1"
_DEFERRED = ("HOLD_RESEARCH", "RESEARCH_UNMEASURABLE", "RESEARCH_INVALID")
_ROLES = ("supervisor", "author", "witness", "reader")


def _is_deferred(plan, end):
    return bool(
        plan.get("closure") == _CLOSURE
        and end
        and (end["status"] in _DEFERRED or (end["status"] == "EXPIRED" and "obstruction" in end))
    )


def _conditional(p):
    return any(v.get("funding", {}).get("basis") == "CONDITIONAL" for v in p["options"].values())


def _separate(paths):
    seen = []
    for path in paths:
        signals._layout(path)
        key = s._identity(path)
        check(
            all(not key.is_relative_to(p) and not p.is_relative_to(key) for p in seen), "DUTY_PATH"
        )
        seen.append(key)


def _original_contract(entry):
    source = entry["proposal"]["body"]["study"].get("preparation", {}).get("freshness", {})
    return source.get("xperp_source") == qualification.prep.fresh.BOOK_FIRST


def _sequence(office, vault, days):
    """Retain the multi-day planner and single-study separation across daily copies."""
    paths = [office, vault]
    keys = {k: set() for k in ("author", "witness")}
    previous = None
    for entry in days:
        p = entry["preview"]["body"]
        check(
            p["status"] == "PLAN_ONLY" and p["channels"] == sorted(study.CHANNELS), "DUTY_CONFLICT"
        )
        check(_original_contract(entry) == _original_contract(days[0]), "ORIGINAL_PROFILE")
        if _original_contract(entry):
            check(p["minutes"] == 960 and _conditional(p), "ORIGINAL_SCOPE")
            if previous:
                a, b = (previous["windows"][name] for name in ("A", "B"))
                check(
                    a["first_close_ns"] == p["lock_before_ns"] + s.MIN
                    and a["last_close_ns"] < b["first_close_ns"]
                    and b["last_close_ns"] < p["ready_after_ns"],
                    "ORIGINAL_GRID",
                )
        if previous:
            check(
                all(
                    p[k] == previous[k] + s.DAY
                    for k in ("open_ns", "start_ns", "development_ns", "due_ns")
                ),
                "DUTY_SEQUENCE",
            )
            last = max(v["points"][-1]["at_ns"] for v in previous["options"].values())
            first = min(v["points"][0]["at_ns"] for v in p["options"].values())
            check(
                previous["ready_after_ns"] < p["preparation_ns"]
                and first - 6000 * NS > last + s.MIN,
                "DUTY_OVERLAP",
            )
        paths.extend([Path(p["root"]), *(Path(v[0]) for v in p["paths"])])
        for pair in entry["proposal"]["body"]["study"]["journal"]["keys"].values():
            for role in keys:
                keys[role].add(pair[role])
        previous = p
    check(keys["author"].isdisjoint(keys["witness"]), "DUTY_SELF_CONFIRMATION")
    _separate(paths)


def propose(office, vault, entries, *, revision, operator):
    """Read-only proposal. An independent caller must retain and admit the returned pin."""
    h.attribution._offline()
    check(type(operator) is str and operator.strip() and len(entries) >= 2, "DUTY_SUCCESSOR")
    days = []
    for root, proposal, pin in entries:
        preview = ready.preview(root, proposal, trusted=pin, revision=revision)
        days.append(dict(preview=preview, proposal=proposal))
    _sequence(office, vault, days)
    return s.sealed(
        dict(
            schema=_VERSION,
            closure=_CLOSURE,
            revision=revision,
            operator=operator,
            office=_identity(office),
            vault=_identity(vault),
            days=days,
            authority="NONE",
        )
    )


def _worker(root, veto):
    inbox = signals.SignalIntake(
        root / "copy", signals._unavailable, signals._unavailable, supply._stop(root, veto)
    )
    return inbox._worker(signals._layout(inbox.root))


def _verify(entry, revision):
    p = entry["preview"]["body"]
    fresh = ready.preview(
        Path(p["root"]), entry["proposal"], trusted=p["proposal"], revision=revision
    )["body"]
    check(
        p["checked_ns"] <= fresh["checked_ns"]
        and dict(p, checked_ns=fresh["checked_ns"]) == fresh
        and fresh["status"] == "PLAN_ONLY",
        "DUTY_PREVIEW",
    )


def _approval(value, plan):
    check(
        type(value) is watch.execution.host.LocalApproval
        and value.operator == plan["operator"]
        and value.approval.strip(),
        "DUTY_OPERATOR",
    )


def _guard(plan, veto, p, *, nested=False):
    # Only the stop callback can run inside the original admission lease.
    # Entry, publication and exit still require an unoccupied offline context.
    a = h.attribution
    case = a.gate._scheduled_case.get()
    if nested and case is not None:
        work, design, pin, _ = s.family._active.get() or (None,) * 4
        receiver, store = signals._layout(Path(p["root"]) / "copy")[:2]
        check(
            a.capture.current_capture_binding_v0() is None
            and a.layers.SLOT3_TESTNET_L10_V1.get() is None
            and a.gate._archive_surface.get() is None
            and watch.intake._research_copy.get() == (receiver, store)
            and work is not None
            and work.parents[2] == store
            and type(case) is a.gate._ScheduledCase,
            "DUTY_CONTEXT",
        )
        d = s.read(design, pin)
        packet = read(work.parent, "admitted.json")
        bound, evidence = packet["binding"], packet["learning_evidence"]
        check(
            d["open_ns"] == p["open_ns"]
            and d["revision"] == p["revision"]
            and case.code_sha == evidence["code_sha"]
            and case.config_hash == evidence["config_hash"]
            and work == store / bound["session"] / bound["review_key"] / "research"
            and d["slot"] == bound["slot"]
            and d["native"] == bound["native"]
            and bound["surface"] == case.surface
            and bound["provenance"] == case.provenance_digest
            and bound["decision"] == case.decision_ref,
            "DUTY_ADMISSION",
        )
    else:
        a._offline()
    for name in ("office", "vault"):
        path = Path(plan[name][0])
        check(path.resolve() == path and _identity(path) == plan[name], "DUTY_STORE")
        check(not os.path.lexists(path / "PAUSE"), "DUTY_PAUSE")
    check(all(not os.path.lexists(Path(path) / "PAUSE") for path, *_ in p["paths"]), "DUTY_PAUSE")
    check(_worker(Path(p["root"]), veto)._veto() is False, "DUTY_VETO")
    storage.check_programme(plan)


def _write(base, name, value, guard):
    guard()
    s.publish_v1(h._safe(base, name), value)
    guard()
    check(read(base, name) == value, "DUTY_READBACK")


def review(packet, *, trusted, keeper):
    """Inspect every day without registration, capability issuance or custody writes."""
    h.attribution._offline()
    plan = s.read(packet, trusted)
    check(
        plan["schema"] == _VERSION
        and plan.get("closure") == _CLOSURE
        and plan["authority"] == "NONE"
        and len(plan["days"]) >= 2,
        "DUTY_BINDING",
    )
    office, vault = (Path(plan[k][0]) for k in ("office", "vault"))
    check(_identity(office) == plan["office"] and _identity(vault) == plan["vault"], "DUTY_STORE")
    _sequence(office, vault, plan["days"])
    rows = []
    for entry in plan["days"]:
        _verify(entry, plan["revision"])
        pin = qualification.verify(plan, entry, keeper, full=True)
        rows.append(dict(preview=entry["preview"]["sha256"], qualification=pin))
    return s.sealed(dict(status="REVIEW_ONLY", programme=trusted, days=rows, authority="NONE"))


def _retain(keeper, entry, pin, guard):
    guard()
    key = "qualified/" + entry["preview"]["sha256"]
    keeper.keep(key, pin)
    guard()
    check(keeper.lookup(key) == pin, "DUTY_QUALIFICATION")


def _reopen(plan, entry, keeper, *, full=False):
    pin = qualification.verify(plan, entry, keeper, full=full)
    check(keeper.lookup("qualified/" + entry["preview"]["sha256"]) == pin, "DUTY_QUALIFICATION")
    return pin


def register(packet, *, trusted, revision, approval, veto, keeper, resume=False):
    """Precommit all days before any selection. No poll, capture or implicit next day."""
    plan = s.read(packet, trusted)
    _approval(approval, plan)
    office, vault = (Path(plan[k][0]) for k in ("office", "vault"))
    entries = []
    for entry in plan["days"]:
        p = s.read(entry["preview"], entry["preview"]["sha256"])
        entries.append((Path(p["root"]), entry["proposal"], p["proposal"]))
    rebuilt = propose(office, vault, entries, revision=revision, operator=approval.operator)["body"]
    check(dict(rebuilt, days=plan["days"]) == plan, "DUTY_BINDING")

    def guard():
        for entry in plan["days"]:
            p = entry["preview"]["body"]
            _guard(plan, veto, p)
            check(now() < p["development_ns"], "DUTY_LATE")

    guard()
    watch.intake.host.clean_revision(revision)
    if resume:
        check(
            keeper.lookup("commission/programme") == trusted
            and keeper.lookup("commission/registered") is None,
            "DUTY_REUSE",
        )
    verified = review(packet, trusted=trusted, keeper=keeper)
    pins = [row["qualification"] for row in verified["body"]["days"]]
    with watch.intake.exclusive_v1(h._safe(vault, "register.lock")):
        # The office mirror is the last publication. Never recreate a lost
        # committed copy or replace a competing plan during recovery.
        check(not os.path.lexists(office / "programme.json"), "DUTY_REUSE")
        pending = os.path.lexists(vault / "programme.json")
        if pending:
            check(
                resume
                and keeper.lookup("programme") == trusted
                and read(vault, "programme.json") == plan,
                "DUTY_REUSE",
            )
        guard()
        for entry, pin in zip(plan["days"], pins, strict=True):
            _retain(keeper, entry, pin, guard)
            _reopen(plan, entry, keeper)
        guard()
        if resume and keeper.lookup(dispatch._KEY) is not None:
            dispatch.verify(office, trusted, keeper, unused=True)
        else:
            check(not pending and keeper.lookup("programme") is None, "DUTY_LOST")
            dispatch.register(office, trusted, keeper)
        guard()
        keeper.keep("programme", trusted)
        check(keeper.lookup("programme") == trusted, "DUTY_CUSTODY")
        if not pending:
            _write(vault, "programme.json", plan, guard)
        else:
            guard()
            check(read(vault, "programme.json") == plan, "DUTY_READBACK")
        _write(office, "programme.json", dict(pin=trusted), guard)


def _busy(root, pin):
    """The same occupancy predicate as SignalIntake, in a different private copy."""
    copy = root / "copy"
    m = read(root, "source/manifest.json")
    check(s.dg(m) == pin, "DUTY_CAPACITY_SOURCE")
    binding = read(copy, "copy.json")
    check(
        s.dg(binding) == m["copy"]
        and binding["folders"] == [_identity(p) for p in signals._layout(copy)],
        "DUTY_CAPACITY_COPY",
    )
    receiver = signals._layout(copy)[0]
    queue = s.journal.Journal(receiver / "receiver")
    uri = watch.intake.review._regular(queue.db).as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        [owner] = db.execute("SELECT * FROM host").fetchall()
        st = queue.db.stat()
        check(
            owner["root"] == str(queue.root)
            and dict(owner, device=st.st_dev, inode=st.st_ino) == binding["hosts"][0],
            "DUTY_HOST",
        )
        # A delivered, still startable queue is an outstanding reservation across
        # copies. It ceases to be one at its native deadline. Uncertainty never ages out.
        return (
            db.execute(
                """SELECT 1 FROM jobs LEFT JOIN runs ON runs.id=jobs.run
            WHERE jobs.state IN ('PREPARING','STARTING','UNCERTAIN')
            OR (jobs.state='QUEUED' AND (runs.deadline IS NULL OR runs.deadline>?)) LIMIT 1""",
                (now() / NS,),
            ).fetchone()
            is not None
        )


@dataclass(frozen=True)
class Programme:
    office: Path
    vault: Path
    trusted: str
    veto: object
    # An external, write-once namespace. lookup returns None only for a new address.
    # Neither the learner nor its market readers receive a storage capability.
    keeper: PinKeeper

    def _plan(self):
        plan = read(self.vault, "programme.json")
        check(
            s.pin(self.trusted)
            and self.keeper.lookup("programme") == self.trusted
            and s.dg(plan) == self.trusted
            and plan["schema"] == _VERSION
            and plan.get("closure") in (None, _CLOSURE)
            and plan["authority"] == "NONE"
            and _identity(self.office) == plan["office"]
            and _identity(self.vault) == plan["vault"]
            and read(self.office, "programme.json") == dict(pin=self.trusted),
            "DUTY_PIN",
        )
        # A new day becomes visible only after its independent receipt.
        while True:
            last = plan["days"][-1]["preview"]
            key = str(last["body"]["open_ns"] + s.DAY) + "/successor"
            entry = self._get(key)
            if entry is None:
                break
            check(
                entry
                and entry["previous"] == last["sha256"]
                and entry["preview"]["body"]["open_ns"] == last["body"]["open_ns"] + s.DAY,
                "DUTY_SEQUENCE",
            )
            plan["days"].append(entry)
        for entry in plan["days"]:
            _reopen(plan, entry, self.keeper)
        return plan

    def follow(self, offer, *, approval):
        """Read the next independently commissioned proposal. No automatic date shifting."""
        plan = self._plan()
        _approval(approval, plan)
        last = plan["days"][-1]["preview"]
        p = last["body"]
        day = p["open_ns"] + s.DAY

        def guard():
            _guard(plan, self.veto, p)
            check(now() < p["development_ns"] + s.DAY, "DUTY_LATE")

        guard()
        item = offer(day, last["sha256"])
        if item is None:
            return False
        # The provider supplies the independently held anchor, never a locally derived approval.
        packet, trusted = item
        body = s.read(packet, trusted)
        check(
            set(body) == {"previous", "root", "proposal", "operator"}
            and body["operator"] == plan["operator"]
            and body["previous"] == last["sha256"],
            "DUTY_PARENT",
        )
        proposal = body["proposal"]
        root = Path(body["root"])
        preview = ready.preview(
            root, proposal, trusted=proposal["sha256"], revision=plan["revision"]
        )
        q = preview["body"]
        entry = dict(preview=preview, proposal=proposal, previous=last["sha256"], offer=trusted)
        _sequence(self.office, self.vault, [*plan["days"], entry])
        storage.check_programme(dict(plan, days=[*plan["days"], entry]))
        pin = qualification.verify(plan, entry, self.keeper, full=True)
        with watch.intake.exclusive_v1(h._safe(self.vault, "register.lock")):
            check(self._plan()["days"][-1]["preview"] == last, "DUTY_COMPETING")
            _guard(plan, self.veto, q)
            _retain(self.keeper, entry, pin, guard)
            _reopen(plan, entry, self.keeper)
            self._put(str(day) + "/successor", entry, guard)
        return True

    def _get(self, key, *, interval=None):
        path = h._safe(self.vault, key + ".json")
        mirror = h._safe(self.office, key + ".json")
        if not os.path.lexists(path):
            check(not os.path.lexists(mirror) and self.keeper.lookup(key) is None, "DUTY_LOST")
            return None
        row = read(self.vault, key + ".json")
        check(
            row["programme"] == self.trusted
            and row["key"] == key
            and row["at_ns"] <= now()
            and self.keeper.lookup(key) == s.dg(row)
            and read(self.office, key + ".json") == dict(pin=s.dg(row)),
            "DUTY_RECEIPT",
        )
        if interval is not None:
            check(
                interval[0] <= row["value"]["proof"]["at_ns"] <= row["at_ns"] < interval[1],
                "FUNDING_STORED_LATE",
            )
        return row["value"]

    def _put(self, key, value, guard):
        row = dict(programme=self.trusted, key=key, at_ns=now(), value=value)
        _write(self.vault, key + ".json", row, guard)
        _write(self.office, key + ".json", dict(pin=s.dg(row)), guard)
        guard()
        self.keeper.keep(key, s.dg(row))
        guard()
        check(self._get(key) == value, "DUTY_LOST")

    def _occupied(self, plan, current):
        for other in plan["days"]:
            p = other["preview"]["body"]
            if current == p["open_ns"]:
                continue
            key = str(p["open_ns"])
            pin = self._get(key + "/manifest")
            if pin is not None and _busy(Path(p["root"]), pin):
                return True
        return False

    def _nomination(self, p):
        # The earliest confirmed LANE_3 publication owns this whole programme.
        # An interrupted capture with no confirmed manifest is not a nomination.
        for entry in self._plan()["days"]:
            previous = entry["preview"]["body"]
            if previous["open_ns"] >= p["open_ns"]:
                break
            key = str(previous["open_ns"])
            pin = self._get(key + "/manifest")
            if pin is None:
                continue
            manifest = read(Path(previous["root"]), "source/manifest.json")
            choice = manifest["first"][key]["choice"]
            check(
                s.dg(manifest) == pin
                and self._get(key + "/claim") == entry["preview"]["sha256"]
                and choice["revision"] == p["revision"]
                and choice["lane"] == "LANE_3"
                and choice["authority"] == "NONE"
                and choice["native"] in p["options"],
                "DUTY_NOMINATION",
            )
            return choice
        return None

    def _prepare(self, entry, guard, stop):
        p = entry["preview"]["body"]
        key = str(p["open_ns"])
        root = Path(p["root"])
        if self._get(key + "/claim") is not None or os.path.lexists(root):
            return "INTERRUPTED_SELECTION"
        if (now() // NS + 1) * NS >= p["development_ns"]:
            return "MISSED"
        _verify(entry, p["revision"])
        nomination = self._nomination(p)
        # Commit before N5. An uncertain acquisition is never automatically repeated.
        self._put(key + "/claim", entry["preview"]["sha256"], guard)
        guard()
        pin = supply.prepare(
            root, entry["proposal"], trusted=p["proposal"], veto=stop, nomination=nomination
        )
        guard()
        ready._open(root, entry["preview"], entry["preview"]["sha256"], pin, stop)
        self._put(key + "/manifest", pin, guard)
        return None

    def _supervise(self, plan, p, pin, approval, stop, guard):
        root = Path(p["root"])
        with (
            watch.intake.exclusive_v1(h._safe(self.vault, "capacity.lock")),
            history.bind(self, plan, p, guard),
        ):
            guard()
            report = supply.advance(
                root,
                trusted=pin,
                veto=stop,
                approval=approval,
                occupied_elsewhere=lambda: self._occupied(plan, p["open_ns"]),
                **({"programme": self} if _conditional(p) else {}),
            )
        guard()
        [row] = report["days"]
        check(
            row["open_ns"] == p["open_ns"]
            and row["due_ns"] == p["due_ns"]
            and report["authority"] == "NONE",
            "DUTY_REPORT",
        )
        result = dict(
            status=row["status"],
            wake_ns=report["wake_ns"],
            alerts=report["alerts"],
            **{
                k: row[k]
                for k in (
                    "phase",
                    "minutes",
                    "reason",
                    "obstruction",
                    "known_ns",
                    "deadline_ns",
                    "source",
                    "request_pin",
                    "retry_pin",
                    "attempt_no",
                )
                if k in row
            },
        )
        if report["status"] == "SERIES_ENDED":
            check(row["status"] in watch._DONE, "DUTY_END")
            result.update(report=s.dg(report), manifest=pin)
        else:
            check(
                report["status"] == "PENDING" and row["status"] not in watch._DONE, "DUTY_PENDING"
            )
        return result

    def _external(self, p, pin, role, sign, stop, guard):
        root = Path(p["root"])

        def signed(channel, message):
            guard()
            result = sign(channel, message)
            guard()
            return result

        args = dict(trusted=pin, veto=stop, role=role, sign=signed)
        at = now()
        if at < p["preparation_ns"]:
            rows = study.protocol.requested(root, **args)
            [answer] = rows.values()
            return dict(
                answer,
                wake_ns=min(
                    answer.get("wake_ns", answer.get("until_ns", p["preparation_ns"])),
                    p["preparation_ns"],
                ),
            )
        if at < p["lock_before_ns"] and not any(
            h._safe(root, "source/context").glob("*/observation/request.json")
        ):
            prefix = study.preparation.requested(root, **args)
            guard()
            protocol = study.protocol.requested(root, **args)
            if not prefix and not protocol:
                return dict(status="WAIT_DESIGN", wake_ns=p["lock_before_ns"])
            check(len(prefix) == 1 and prefix.keys() == protocol.keys(), "DUTY_CASE")
            return dict(
                status="DESIGN",
                prefix=next(iter(prefix.values())),
                protocol=next(iter(protocol.values())),
                wake_ns=p["lock_before_ns"],
            )
        if at >= p["observation_before_ns"]:
            return dict(status="CLOSED", wake_ns=None)
        rows = study.observer.requested(root, **args)
        if not rows:
            return dict(status="WAIT_LOCK", wake_ns=p["observation_before_ns"])
        [answer] = rows.values()
        return dict(
            answer,
            wake_ns=min(
                answer.get("wake_ns", answer.get("until_ns", p["observation_before_ns"])),
                p["observation_before_ns"],
            ),
        )

    def _final(self, entry, end):
        preview = entry["preview"]
        p = preview["body"]
        root = Path(p["root"])
        key = str(p["open_ns"])
        check(
            self._get(key + "/manifest") == end["manifest"]
            and self._get(key + "/claim") == preview["sha256"],
            "DUTY_ORIGINAL",
        )
        manifest, supervisor = ready._open(
            root, preview, preview["sha256"], end["manifest"], self.veto
        )
        _, worker, history, _ = supervisor._bind(
            manifest["series"], manifest["series"]["sha256"], manifest["copy"]
        )
        final = history.load(full=True, repair=False)
        row = final["days"][0]
        request = None
        if row["status"] == "HOLD_RESEARCH":
            request = watch._verify_files(worker, supervisor.windows.handoff.read_pin, row)
        if "obstruction" in end or "obstruction" in row:
            check(
                all(
                    row[k] == end[k]
                    for k in ("reason", "obstruction", "known_ns", "deadline_ns", "source")
                ),
                "DUTY_OBSTRUCTION",
            )
            watch._verify_files(worker, supervisor.windows.handoff.read_pin, row)
            saved = self._get(key + "/obstruction")
            check(saved and saved["pin"] == end["obstruction"], "DUTY_MEMORY")
        check(
            s.dg(final) == end["report"]
            and len(final["days"]) == 1
            and final["status"] == "SERIES_ENDED"
            and final["authority"] == "NONE"
            and row["open_ns"] == p["open_ns"]
            and row["due_ns"] == p["due_ns"]
            and row["status"] == end["status"]
            and row.get("reason") == end.get("reason"),
            "DUTY_FINAL",
        )
        return row, request

    def _deferred(self, entry, plan, end):
        """Only proven research stops can replace the missing predecessor in the day ledger."""
        p = entry["preview"]["body"]
        key = str(p["open_ns"])

        def guard():
            _guard(plan, self.veto, p)

        guard()
        _reopen(plan, entry, self.keeper, full=True)
        check(
            _is_deferred(plan, end) and "report" in end and self._get(key + "/readback") is None,
            "DUTY_DEFERRED",
        )
        row, request = self._final(entry, end)
        learning = history.Day(self, plan, p, guard).deferred(row, request)
        packet = s.sealed(
            dict(
                status=row["status"],
                reason=row["reason"],
                programme=self.trusted,
                open_ns=p["open_ns"],
                preview=entry["preview"]["sha256"],
                manifest=end["manifest"],
                report=end["report"],
                end=s.dg(end),
                learning=learning,
                authority="NONE",
            )
        )
        guard()
        check(
            self._get(key + "/end") == end
            and self._get(key + "/deferred") in (None, packet["sha256"]),
            "DUTY_DEFERRED_CHANGED",
        )
        return packet

    def _one(self, plan, entry, role, approval, sign):
        preview = entry["preview"]
        p = preview["body"]
        root = Path(p["root"])
        key = str(p["open_ns"])

        def guard(*, nested=False):
            _guard(plan, self.veto, p, nested=nested)
            check(not os.path.lexists(self.vault / (key + "/end.json")), "DUTY_ENDED")

        def stop():
            try:
                guard(nested=True)
                return False
            except Exception:
                return True

        end = self._get(key + "/end")
        if end is not None:
            if _is_deferred(plan, end):
                packet = self._deferred(entry, plan, end)
                if role == "reader" and self._get(key + "/deferred") is None:
                    self._put(
                        key + "/deferred", packet["sha256"], lambda: _guard(plan, self.veto, p)
                    )
                return end
            if "report" in end:
                self._final(entry, end)
            if role == "reader" and end["status"] == "MEASURED":
                packet = self.readback(p["open_ns"])
                proof = s.read(packet, packet["sha256"])
                check(
                    proof["status"] == "READBACK_ONLY"
                    and proof["authority"] == "NONE"
                    and proof["preview"] == preview["sha256"]
                    and proof["manifest"] == end["manifest"]
                    and proof["report"] == end["report"],
                    "DUTY_READBACK",
                )
                receipt = dict(
                    status="READBACK_ONLY",
                    report=end["report"],
                    readback=packet["sha256"],
                    wake_ns=None,
                )
                prior = self._get(key + "/readback")
                if prior is None:
                    self._put(key + "/readback", receipt, lambda: _guard(plan, self.veto, p))
                else:
                    check(prior == receipt, "DUTY_READBACK")
                return receipt
            return end
        if role == "reader":
            return dict(status="WAIT_REPORT", wake_ns=now() + s.MIN)
        check(now() >= p["checked_ns"], "DUTY_CLOCK")
        if now() < p["start_ns"]:
            return dict(status="SCHEDULED", wake_ns=p["start_ns"])
        guard()
        pin = self._get(key + "/manifest")
        if pin is None:
            if role != "supervisor":
                return dict(status="WAIT_MANIFEST", wake_ns=p["development_ns"])
            _reopen(plan, entry, self.keeper, full=True)
            error = self._prepare(entry, guard, stop)
            if error:
                result = dict(status=error, wake_ns=None)
                self._put(key + "/end", result, lambda: _guard(plan, self.veto, p))
                return result
            pin = self._get(key + "/manifest")
        check(
            self._get(key + "/claim") == preview["sha256"]
            and s.pin(pin)
            and s.dg(read(root, "source/manifest.json")) == pin,
            "DUTY_ORIGINAL",
        )
        budget = None
        if _conditional(p):
            manifest = read(root, "source/manifest.json")
            check(s.dg(manifest) == pin, "DUTY_ORIGINAL")
            budget = ready.funding.advance(self, entry, manifest, role, sign, guard, now)
            if "status" in budget:
                return budget
        if role == "supervisor":
            result = self._supervise(plan, p, pin, approval, stop, guard)
            if "report" in result:
                if budget is not None and result["status"] == "MEASURED":
                    check("proof" in budget, "FUNDING_INCOMPLETE")
                    ready.readback(
                        root,
                        preview,
                        preview_pin=preview["sha256"],
                        trusted=pin,
                        report_pin=result["report"],
                        veto=stop,
                        programme=self,
                    )
                    result["funding"] = budget["proof"]
                self._put(key + "/end", result, lambda: _guard(plan, self.veto, p))
                return result
        else:
            result = self._external(p, pin, role, sign, stop, guard)
        if budget is not None and "wake_ns" in budget:
            if result["status"] == "CLOSED":
                return dict(status="SCHEDULED", wake_ns=budget["wake_ns"])
            result["wake_ns"] = min(result.get("wake_ns") or budget["wake_ns"], budget["wake_ns"])
        return result

    def poll(self, role, *, approval=None, sign=None, opening=None):
        """One pass per due day. Pass only the capability of the calling participant."""
        return self._poll(role, approval, sign, opening, {})

    def _poll(self, role, approval, sign, opening, completed):
        plan = self._plan()
        check(role in _ROLES, "DUTY_ROLE")
        if role == "supervisor":
            _approval(approval, plan)
            check(sign is None, "DUTY_SIGNER")
        elif role == "reader":
            check(sign is None and approval is None, "DUTY_SIGNER")
        else:
            check(callable(sign) and approval is None, "DUTY_SIGNER")
        entries = [
            e for e in plan["days"] if opening is None or opening == e["preview"]["body"]["open_ns"]
        ]
        check(entries, "DUTY_DAY")
        results = []
        for entry in entries:
            p = entry["preview"]["body"]

            def guard(p=p):
                _guard(plan, self.veto, p)

            guard()
            if p["open_ns"] in completed:
                results.append(completed[p["open_ns"]])
                continue
            lock = f"{p['open_ns']}-{role}.lock"
            with watch.intake.exclusive_v1(h._safe(self.office, lock)):
                try:
                    with dispatch.programme(
                        self.office,
                        self.trusted,
                        self.keeper,
                        p["observation_before_ns"],
                        opening=p["open_ns"],
                        role=role,
                    ):
                        state = self._one(plan, entry, role, approval, sign)
                except (
                    ValueError,
                    RuntimeError,
                    OSError,
                    LookupError,
                    TypeError,
                    sqlite3.Error,
                ) as exc:
                    guard()
                    state = dict(status="FAULT", reason=watch._fault(exc), wake_ns=None)
                guard()
                row = dict(open_ns=p["open_ns"], due_ns=p["due_ns"], **state)
                self._notice(role, row, guard)
                results.append(row)
        last = plan["days"][-1]["preview"]["body"]
        successor = last["open_ns"] + s.DAY
        start = last["start_ns"] + s.DAY
        deadline = last["development_ns"] + s.DAY
        missing = dict(
            open_ns=successor,
            due_ns=last["due_ns"] + s.DAY,
            start_ns=start,
            development_ns=deadline,
            status="MISSED" if now() >= deadline else "NO_SUCCESSOR",
        )
        if role == "supervisor" and opening in (None, last["open_ns"]):
            self._notice(role, missing, guard)
        return s.sealed(
            dict(
                programme=self.trusted, role=role, days=results, next_day=missing, authority="NONE"
            )
        )

    def _notice(self, role, row, guard):
        # Clock heartbeats must not produce an unbounded outbox of identical requests.
        item = dict(
            programme=self.trusted,
            role=role,
            authority="NONE",
            state={k: v for k, v in row.items() if k != "wake_ns" or role in ("author", "witness")},
        )
        name = s.dg(item)
        location = f"outbox/{role}/{name}.json"
        if not os.path.lexists(self.office / location):
            _write(self.office, location, item, guard)
        check(read(self.office, location) == item, "DUTY_NOTICE")

    def deliver(self, notify, *, role=None):
        """Idempotent receiver acknowledges the notice digest, never an approval."""
        plan = self._plan()

        def guard():
            _guard(plan, self.veto, plan["days"][0]["preview"]["body"])

        guard()
        sent = 0
        if role is None:
            return sum(self.deliver(notify, role=k) for k in _ROLES)
        check(role in _ROLES, "DUTY_ROLE")
        with watch.intake.exclusive_v1(h._safe(self.office, role + "-notify.lock")):
            for path in sorted(h._safe(self.office, "outbox/" + role).glob("*.json")):
                key = path.stem
                ack = "ack/" + path.name
                if os.path.lexists(self.office / ack):
                    check(read(self.office, ack) == dict(notice=key), "DUTY_ACK")
                    continue
                item = read(self.office, "outbox/" + role + "/" + path.name)
                check(item["programme"] == self.trusted and key == s.dg(item), "DUTY_NOTICE")
                guard()
                for entry in plan["days"]:
                    p = entry["preview"]["body"]
                    if p["open_ns"] == item["state"]["open_ns"]:
                        _guard(plan, self.veto, p)
                check(notify(key, item) == key, "DUTY_DELIVERY")
                _write(self.office, ack, dict(notice=key), guard)
                sent += 1
        return sent

    def drive(
        self, role, *, event, notify, retry_ns, approval=None, sign=None, opening=None, offer=None
    ):
        """Independent event loops. Timers also cover lost notifications. No installation."""
        check(s.stamp(retry_ns) and retry_ns < NS, "DUTY_RETRY")
        check(
            offer is None or (role == "supervisor" and opening is None and callable(offer)),
            "DUTY_PROVIDER",
        )
        # Only this invocation's already verified terminal rows can be skipped.
        # A cold caller always reopens the receipts and native end report.
        completed = {}
        while True:
            event.clear()
            state = self._poll(role, approval, sign, opening, completed)
            if offer is not None:
                last = self._plan()["days"][-1]["preview"]["body"]
                if now() < last["development_ns"] + s.DAY:
                    try:
                        if self.follow(offer, approval=approval):
                            continue
                    except (ValueError, RuntimeError, OSError, LookupError, TypeError) as exc:
                        plan = self._plan()
                        self._notice(
                            role,
                            dict(
                                state["body"]["next_day"],
                                status="SUCCESSOR_FAULT",
                                reason=watch._fault(exc),
                            ),
                            lambda: _guard(plan, self.veto, last),
                        )
            waits = []
            try:
                self.deliver(notify, role=role)
            except (OSError, RuntimeError, ValueError):
                # An unavailable recipient may delay its own ack, never another day's poll.
                self._plan()
                waits.append(now() + retry_ns)
            before = now()
            for row in state["body"]["days"]:
                if row["status"] in (
                    *watch._DONE,
                    "INTERRUPTED_SELECTION",
                    "CLOSED",
                    "READBACK_ONLY",
                ):
                    completed[row["open_ns"]] = row
                    continue
                due = row.get("wake_ns")
                if (
                    role == "reader"
                    or row["status"]
                    in (
                        "WAIT_POINT",
                        "WAIT_TICK",
                        "WAIT_CAPTURE",
                        "WAIT_PHASE",
                        "WAIT_CLOSE",
                        "OBSERVED",
                        "SCHEDULED",
                        "QUALIFIED",
                        "REJECTED",
                    )
                ) and due:
                    waits.append(due)
                elif (
                    role == "supervisor"
                    and due
                    and row["status"] == "WAIT_SIGNAL"
                    and before < row["due_ns"]
                ):
                    waits.append(min(due, row["due_ns"]))
                else:
                    waits.append(
                        min(before + retry_ns, due) if due and due > before else before + retry_ns
                    )
            if opening is None and state["body"]["next_day"]["status"] != "MISSED":
                waits.append(state["body"]["next_day"]["development_ns"])
            if not waits:
                return state
            wake = min(*waits, before + s.MIN)
            if wake > before:
                notified = event.wait((wake - before) / NS)
                check(
                    now() > before and (notified is True or (notified is False and now() >= wake)),
                    "DUTY_WAKE",
                )

    def day_close(self, opening):
        """Read a final disposition. Missing, unresolved and active cases stay blocked."""
        plan = self._plan()
        [entry] = [e for e in plan["days"] if e["preview"]["body"]["open_ns"] == opening]
        end = self._get(f"{opening}/end")
        if _is_deferred(plan, end):
            return self._deferred(entry, plan, end)
        return self.readback(opening)

    def readback(self, opening):
        """A missing predecessor comparison never becomes a positive overlap."""
        plan = self._plan()
        packet = self._single_readback(opening, plan)
        first = plan["days"][0]
        if not _original_contract(first) or first["preview"]["body"]["open_ns"] == opening:
            return packet
        previous = opening - s.DAY
        end = self._get(f"{previous}/end")
        if _is_deferred(plan, end):
            [entry] = [e for e in plan["days"] if e["preview"]["body"]["open_ns"] == previous]
            parent = self._deferred(entry, plan, end)
            body = s.read(packet, packet["sha256"])
            origin = self._get("learning-origin")
            check(
                origin
                and origin["scope"]["revision"] == plan["revision"]
                and body["learning"]["origin"]
                == s.dg(origin)
                == parent["body"]["learning"]["origin"]
                and all(body["day"][k] == origin["scope"][k] for k in ("native", "instrument"))
                and body["day"]["status"] == "MEASURED"
                and body["day"]["open_ns"] == opening
                and self._plan() == plan,
                "DUTY_PAIR",
            )
            gap = dict(
                status="NOT_COMPARABLE",
                previous=previous,
                current=opening,
                reason=end["reason"],
                status_before=end["status"],
                parent=parent["sha256"],
                authority="NONE",
            )
            return s.sealed(dict(body, pair_gap=gap))
        evidence = self._originals(previous, plan, packet)
        return s.sealed(dict(s.read(packet, packet["sha256"]), originals=evidence))

    def series_close(self):
        """Reconcile every commissioned day with its independently retained reader receipt."""
        plan = self._plan()
        check(plan.get("closure") == _CLOSURE, "DUTY_CLOSURE")
        days = []
        pairs = []
        prior = None
        for entry in plan["days"]:
            p = entry["preview"]["body"]
            opening = p["open_ns"]
            key = str(opening)
            packet = self.day_close(opening)
            proof = s.read(packet, packet["sha256"])
            end = self._get(key + "/end")
            measured = end["status"] == "MEASURED"
            check(
                proof["authority"] == "NONE"
                and proof["preview"] == entry["preview"]["sha256"]
                and proof["report"] == end["report"]
                and proof["manifest"] == end["manifest"],
                "DUTY_CLOSURE",
            )
            if measured:
                check(
                    proof["status"] == "READBACK_ONLY"
                    and proof["day"]["open_ns"] == opening
                    and proof["day"]["status"] == "MEASURED"
                    and self._get(key + "/deferred") is None
                    and self._get(key + "/readback")
                    == dict(
                        status="READBACK_ONLY",
                        report=end["report"],
                        readback=packet["sha256"],
                        wake_ns=None,
                    ),
                    "DUTY_READBACK",
                )
            else:
                check(
                    _is_deferred(plan, end)
                    and proof["status"] == end["status"]
                    and proof["open_ns"] == opening
                    and self._get(key + "/deferred") == packet["sha256"],
                    "DUTY_DEFERRED",
                )
            comparison = {}
            if measured:
                comparison["edge"] = proof["edge"]
                if prior is not None:
                    comparison["replication"] = qualification.replicate(prior, proof)
            prior = proof if measured else None
            if days and _original_contract(entry):
                left = days[-1]
                pair = dict(previous=left["open_ns"], current=opening)
                if measured and left["status"] == "MEASURED":
                    originals = proof["originals"]
                    result = s.read(originals, originals["sha256"])
                    check(
                        result["minutes"] == 720
                        and result["programme"] == self.trusted
                        and result["replication"] == comparison["replication"]
                        and result["authority"] == "NONE"
                        and result["status"] == "READBACK_ONLY"
                        and "pair_gap" not in proof,
                        "DUTY_PAIR",
                    )
                    pair.update(
                        status="VERIFIED", minutes=result["minutes"], originals=originals["sha256"]
                    )
                else:
                    check(
                        "originals" not in proof
                        and (not measured or proof["pair_gap"]["parent"] == left["receipt"]),
                        "DUTY_PAIR",
                    )
                    pair.update(
                        status="NOT_COMPARABLE",
                        missing=[
                            d
                            for d, valid in (
                                (left["open_ns"], left["status"] == "MEASURED"),
                                (opening, measured),
                            )
                            if not valid
                        ],
                    )
                pairs.append(pair)
            days.append(
                dict(
                    open_ns=opening,
                    status=end["status"],
                    reason=end.get("reason"),
                    report=end["report"],
                    receipt=packet["sha256"],
                    **comparison,
                )
            )
        check(self._plan() == plan, "DUTY_CHANGED")
        return s.sealed(
            dict(
                policy=_CLOSURE,
                programme=self.trusted,
                authority="NONE",
                status="MEASURED_SERIES"
                if all(d["status"] == "MEASURED" for d in days)
                else "INCOMPLETE",
                days=days,
                pairs=pairs,
                learning_effect_confirmed=False,
            )
        )

    def _single_readback(self, opening, plan):
        """Consume the three retained originals only. Never infer a measured day."""
        [entry] = [e for e in plan["days"] if e["preview"]["body"]["open_ns"] == opening]
        p = entry["preview"]["body"]
        _guard(plan, self.veto, p)
        qualification_pin = _reopen(plan, entry, self.keeper, full=True)
        key = str(opening)
        end = self._get(key + "/end")
        pin = self._get(key + "/manifest")
        check(
            end
            and end["status"] == "MEASURED"
            and end["manifest"] == pin
            and self._get(key + "/claim") == entry["preview"]["sha256"],
            "DUTY_UNMEASURED",
        )

        def stop():
            _guard(plan, self.veto, p, nested=True)
            return False

        calendar = None
        if _conditional(p):
            manifest = read(Path(p["root"]), "source/manifest.json")
            check(s.dg(manifest) == pin, "DUTY_ORIGINAL")
            calendar = ready.funding.advance(self, entry, manifest, "reader", None, stop, now)
            check(calendar["proof"] == end["funding"], "FUNDING_READBACK")
        learning = history.Day(self, plan, p, stop).readback(campaign=_original_contract(entry))
        packet = ready.readback(
            Path(p["root"]),
            entry["preview"],
            preview_pin=entry["preview"]["sha256"],
            trusted=pin,
            report_pin=end["report"],
            **({"programme": self} if calendar is not None else {}),
            veto=stop,
        )

        body = s.read(packet, packet["sha256"])
        edge = qualification.assess(
            entry, self.keeper.original(qualification_pin), qualification_pin, body["day"], learning
        )
        if _original_contract(entry):
            check(learning["forward"]["campaign"], "DUTY_LEARNING")
            return s.sealed(dict(body, learning=learning, edge=edge))
        return s.sealed(dict(body, edge=edge))

    def originals(self, opening):
        """Cold cross-check of one measured A/B pair against the next complete 08c grid."""
        return self._originals(opening, self._plan(), None)

    def _originals(self, opening, plan, successor):
        entries = {e["preview"]["body"]["open_ns"]: e for e in plan["days"]}
        days = (opening, opening + s.DAY)
        check(all(day in entries for day in days), "ORIGINAL_PAIR")
        first, second = [entries[day]["preview"]["body"] for day in days]

        def guard():
            for day in (first, second):
                _guard(plan, self.veto, day)
                check(supply._stop(Path(day["root"]), self.veto)() is False, "ORIGINAL_STOP")

        guard()
        packets = [
            self._single_readback(opening, plan),
            successor if successor is not None else self._single_readback(days[1], plan),
        ]
        left, right = [s.read(packet, packet["sha256"]) for packet in packets]
        origin = self._get("learning-origin")
        check(
            origin
            and origin["scope"]["revision"] == plan["revision"]
            and all(
                row["status"] == "READBACK_ONLY"
                and row["authority"] == "NONE"
                and s.pin(row.get("funding"))
                and row["preview"] == entries[day]["preview"]["sha256"]
                and row["day"]["status"] == "MEASURED"
                and all(row["day"][k] == origin["scope"][k] for k in ("native", "instrument"))
                for day, row in zip(days, (left, right), strict=True)
            ),
            "ORIGINAL_BINDING",
        )
        case = self._get(str(opening) + "/research")
        check(case and case["origin"] == s.dg(origin), "ORIGINAL_CASE")
        work = h._safe(history._store(first), case["case"] + "/research")

        def check_stop():
            for day in (first, second):
                check(supply._stop(Path(day["root"]), self.veto)() is False, "ORIGINAL_STOP")
                check(
                    all(not os.path.lexists(Path(path) / "PAUSE") for path, *_ in day["paths"])
                    and all(
                        not os.path.lexists(root / "PAUSE") for root in (self.office, self.vault)
                    ),
                    "DUTY_PAUSE",
                )

        evidence = ready.originals(first, second, left, right, work, check_stop)
        guard()
        check(self._plan() == plan and self._get("learning-origin") == origin, "ORIGINAL_CHANGED")
        return s.sealed(
            dict(
                status="READBACK_ONLY",
                authority="NONE",
                programme=self.trusted,
                origin=s.dg(origin),
                days=[packet["sha256"] for packet in packets],
                replication=qualification.replicate(left, right),
                **evidence,
            )
        )
