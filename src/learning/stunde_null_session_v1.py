"""Offline session continuity for the four regular A readers. No host or service entry point."""

from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from src.learning import stunde_null_dual_a_v1 as dual

a = dual.original
dg = dual.store.digest_v1
ns = dual.meta._ns
SLOTS = (1, 2, 4, 5)
VERSION = "stunde_null_session.v1"


def _check(ok, reason):
    if not ok:
        raise ValueError("SESSION_" + reason)


def _utc(at):
    return a.core._z(pd.Timestamp(at, tz="UTC"))


def _paths(root, witness, veto):
    a._offline()
    _check(veto is False, "VETO")
    for path, name in ((root, "stunde-null-session-a"), (witness, "stunde-null-session-pins")):
        _check(path.name == name and path.is_dir() and path.resolve() == path, "PATH")
        reserved = Path.home() / ".local/state/peak_trade"
        _check(
            not path.is_relative_to(reserved)
            and not reserved.is_relative_to(path)
            and not (path / "PAUSE").exists()
            and not (path / "PAUSE").is_symlink(),
            "STOP",
        )
        dual.require_nonlive_write_paths_v1(path)
        dual.reject_reserved_learning_target(path, directory=True)
    _check(root not in witness.parents and witness not in root.parents, "SEPARATION")
    return [[str(p), p.stat().st_dev, p.stat().st_ino] for p in (root, witness)]


def _read(path):
    _check(path.resolve() == path and path.is_file() and path.stat().st_nlink == 1, "FILE")
    data = dual.store.read_v1(path)
    dual.recovery._match(path, data)
    return data


def _scope(run, bundle, trusted):
    dual._run(run)
    data = dual.read(bundle, trusted)
    source = data["shared"]["body"]["question"]["scope"]
    _check(data["mode"] == "LEARNING" and not run.manual, "MODE")
    return dict(native=source["native"], instrument=source["instrument"], git_sha=run.sha)


@dataclass(frozen=True)
class Sessions:
    """One fixed selection. Retain the origin pin and the independent witness across restarts."""

    root: Path
    witness: Path
    trusted: str

    @classmethod
    def initialize(cls, root, witness, run, bundle, *, bundle_pin, veto):
        paths = _paths(root, witness, veto)
        _check(not any(root.iterdir()) and not any(witness.iterdir()), "NONEMPTY")
        scope = _scope(run, bundle, bundle_pin)
        dual._case(
            run,
            bundle,
            bundle_pin,
            dict.fromkeys(("1", "2")),
            {str(s): None for s in SLOTS},
            dual.time_ns(),
        )
        (root / "originals").mkdir(mode=0o700)
        origin = dict(schema=VERSION, paths=paths, scope=scope, first=bundle_pin, **dual.LIMITS)
        dual._save(root / "origin.json", origin)
        dual._save(witness / "origin.json", origin)
        return cls(root, witness, dg(origin))

    @property
    def sources(self):
        return self.root / "originals"

    def _workspace(self, run):
        return a.core._safe(self.root, f"runs/{run.id}/stunde-null-dual-a")

    @contextmanager
    def _locked(self, veto, *, readonly=False):
        paths = _paths(self.root, self.witness, veto)
        with dual.recovery.exclusive_v1(self.root / ".lock"):
            _check(
                self.sources.is_dir()
                and self.sources.resolve() == self.sources
                and not (self.sources / "PAUSE").exists()
                and not (self.sources / "PAUSE").is_symlink(),
                "SOURCE",
            )
            origin = _read(self.root / "origin.json")
            _check(
                dg(origin) == self.trusted
                and origin == _read(self.witness / "origin.json")
                and origin["paths"] == paths
                and origin["schema"] == VERSION,
                "ORIGIN",
            )
            draft = self.witness / "inflight.json"
            if draft.exists() or draft.is_symlink():
                _check(not readonly, "UNCONFIRMED")
                self._confirm(_read(draft))
            yield origin, self._events()
            _check(_paths(self.root, self.witness, veto) == paths, "MOVED")

    def _events(self):
        events = []
        folder = a.core._safe(self.root, "journal")
        names = {p.name for p in folder.iterdir()} if folder.exists() else set()
        pins = {p.name for p in self.witness.iterdir()} - {"origin.json"}
        _check(names == pins == {f"{i}.json" for i in range(len(pins))}, "GAP")
        previous = self.trusted
        for i in range(len(pins)):
            item = _read(folder / f"{i}.json")
            _check(
                item["previous"] == previous
                and item["ordinal"] == i
                and item["authority"] == "NONE"
                and (not events or item["at"] >= events[-1]["at"]),
                "ORDER",
            )
            previous = dg(item)
            witness = _read(self.witness / f"{i}.json")
            if item["kind"] == "RESERVED":
                confirmed = witness["confirmed_ns"]
                _check(
                    item["at"] <= confirmed < item["term"]["due"] * 10**9
                    and confirmed <= dual.time_ns(),
                    "RESERVATION_TIME",
                )
                _check(witness == dict(tip=previous, confirmed_ns=confirmed), "WITNESS")
            else:
                _check(witness == dict(tip=previous), "WITNESS")
            events.append(item)
        _check(not events or events[-1]["at"] <= dual.time_ns(), "CLOCK")
        return events

    def _append(self, events, run, kind, slot, **body):
        now = dual.time_ns()
        _check(not events or events[-1]["at"] <= now, "CLOCK")
        event = dict(
            ordinal=len(events),
            previous=dg(events[-1]) if events else self.trusted,
            run=run.identity(),
            attempt=run.attempt,
            kind=kind,
            slot=slot,
            at=now,
            authority="NONE",
            **body,
        )
        # A retry may finish only this independently staged event, never infer a
        # lost observation from a newer model or reconstruct an unpinned question.
        dual._save(self.witness / "inflight.json", event)
        self._confirm(event)
        return event

    def _confirm(self, event):
        i = event["ordinal"]
        _check(type(i) is int and i >= 0 and event["at"] <= dual.time_ns(), "DRAFT")
        name = f"{i}.json"
        before = self.trusted if i == 0 else _read(self.witness / f"{i - 1}.json")["tip"]
        _check(
            event["previous"] == before and not (self.witness / f"{i + 1}.json").exists(), "DRAFT"
        )
        draft = self.witness / "inflight.json"
        _check(_read(draft) == event, "DRAFT")
        dual._save(a.core._safe(self.root, "journal/" + name), event)
        tip = dict(tip=dg(event))
        if event["kind"] == "RESERVED":
            path = self.witness / name
            confirmed = _read(path)["confirmed_ns"] if path.exists() else dual.time_ns()
            _check(event["at"] <= confirmed <= dual.time_ns(), "CLOCK")
            _check(confirmed < event["term"]["due"] * 10**9, "RESERVATION_TIME")
            tip["confirmed_ns"] = confirmed
        dual._save(self.witness / name, tip)
        _check(_read(draft) == event, "DRAFT")
        draft.unlink()
        dual.store._sync_dir(self.witness)

    def _history(self, events, slot):
        entries = []
        for e in events:
            if e["kind"] == "CLOSED" and e["slot"] == slot:
                case = a.core._safe(self.sources, e["case"])
                _check(dual.pin(e["source"]) and dual.pin(e["question"]), "PINS")
                # Neither a partial write nor an unrelated forward.json is a new ancestor.
                day = a.core._safe(self.root, f"runs/{e['run_id']}/stunde-null-dual-a")
                receipt = dual._load(day / f"regular-{slot}.json", e["regular"], "REGULAR")
                row = receipt["lineage"][-1]
                _check(
                    receipt["generation"] == e["binding"]
                    and receipt["receiver"] == f"A_{slot}"
                    and row["archive"] == e["source"]
                    and row["question"] == e["question"]
                    and row["next_plan"] == e["next_plan"]
                    and row["model_after"] == e["model"],
                    "REGULAR",
                )
                entries.append((case, case / "research", e["question"], e["source"]))
        return entries

    @staticmethod
    def _current(events, run):
        dual._run(run)
        active = [e for e in events if e["run"] == run.identity()]
        _check(
            active and active[-1] == events[-1] and active[0]["attempt"] == run.attempt,
            "GENERATION",
        )
        return active

    @staticmethod
    def _next(events, run):
        dual._run(run)
        _check(
            not run.manual and all(e["run_id"] != run.id for e in events if e["kind"] == "BEGIN"),
            "REPEAT",
        )
        if events:
            _check(
                {
                    e["slot"]
                    for e in events
                    if e["run"] == events[-1]["run"] and e["kind"] in ("CLOSED", "EXPIRED")
                }
                == set(SLOTS)
                and events[-1]["at"] < dual._run(run),
                "INCOMPLETE",
            )

    def reserve_term(self, previous, receiver, term, *, calendar_pin, veto):
        """Seal forecasts against an independently booked day, before its signal exists."""
        with self._locked(veto) as (origin, events):
            active = self._current(events, previous)
            _check(
                {e["slot"] for e in active if e["kind"] in ("CLOSED", "EXPIRED")} == set(SLOTS),
                "INCOMPLETE",
            )
            booked = dual.scheduled_term(receiver, term, calendar_pin)
            scope = origin["scope"]
            _check(
                booked["revision"] == scope["git_sha"]
                and all(booked[k] == scope[k] for k in ("native", "instrument"))
                and dual._run(previous) < booked["due"] * 10**9,
                "SELECTION",
            )
            if events[-1]["kind"] == "RESERVED":
                saved = events[-1]
                _check(saved["term"] == booked and saved["receiver"] == str(receiver), "REBIND")
                return saved
            issued = dual.time_ns()
            _check(booked["booked_ns"] <= issued < booked["due"] * 10**9, "RESERVATION_TIME")
            forecasts = {}
            for ref in dual.PAIRS.values():
                prefix = self._history(events, ref)
                if len(prefix) >= 2:
                    rows = dual._history(prefix, ref)
                    forecasts[str(ref)] = dual._projection(ref, prefix, rows, issued)
            _check(forecasts, "NO_REFERENCE")
            dual.unclaimed_term(receiver, booked)
            _check(dual.time_ns() < booked["due"] * 10**9, "RESERVATION_TIME")
            return self._append(
                events,
                previous,
                "RESERVED",
                3,
                term=booked,
                receiver=str(receiver),
                forecasts=forecasts,
                issued_ns=issued,
            )

    def _scheduled(self, events, run, *, write=False, veto=False):
        if not events or events[-1]["kind"] != "RESERVED":
            return None
        order = events[-1]
        receipt = dual.delivered_term(Path(order["receiver"]), order["term"], run, dual.time_ns())
        root = self._workspace(run)
        _check(not (root / "reservation.json").exists(), "CONFLICT")
        plans = dict.fromkeys(("1", "2"))
        for ref in dual.PAIRS.values():
            path = root / f"plan-{ref}.json"
            projection = order["forecasts"].get(str(ref))
            if projection is None:
                _check(not path.exists(), "UNREGISTERED")
                continue
            _check(
                projection["reference"] == ref
                and projection["issued_ns"]
                == order["issued_ns"]
                <= order["at"]
                < order["term"]["due"] * 10**9,
                "FORECAST",
            )
            packet = dual._address(run, projection)
            if write:
                with dual._write(root, veto):
                    dual._save(path, packet)
            else:
                _check(_read(path) == packet, "FORECAST")
            plans[str(ref)] = packet["sha256"]
        return dict(order=dg(order), delivery=receipt, plans=plans)

    def reserve(self, run, *, veto):
        """Optional independent comparisons. They must be fixed before run creation."""
        with self._locked(veto) as (origin, events):
            self._next(events, run)
            _check(not events or events[-1]["kind"] != "RESERVED", "CONFLICT")
            _check(
                run.sha == origin["scope"]["git_sha"] and dual.time_ns() < dual._run(run),
                "RESERVATION",
            )
            root = self._workspace(run)
            root.mkdir(parents=True, exist_ok=True)
            result = {}
            for slot in (1, 2):
                prefix = self._history(events, slot)
                if len(prefix) >= 2:
                    result[str(slot)] = dual.freeze(root, run, slot, prefix, veto=veto)["sha256"]
            # Missing reference plans must not silently disable a commissioned comparison.
            dual._save(
                root / "reservation.json",
                dict(
                    run=run.identity(),
                    attempt=run.attempt,
                    head=dg(events[-1]) if events else self.trusted,
                    plans=result,
                    authority="NONE",
                ),
            )
            return result

    def begin(self, run, bundle, *, bundle_pin, deadline, veto):
        """The public owner supplies the current generation, never a list of predecessors."""
        with self._locked(veto) as (origin, events):
            scope = _scope(run, bundle, bundle_pin)
            _check(
                scope == origin["scope"] and (events or bundle_pin == origin["first"]), "SELECTION"
            )
            root = self._workspace(run)
            if events and events[-1]["run"] == run.identity():
                first = self._current(events, run)[0]
                _check(first["bundle"] == bundle_pin and first["deadline"] == deadline, "RETRY")
                bound = dual._bound(root, run, bundle, first["binding"])
                self._check_schedule(events, run, first, bound)
                return first
            self._next(events, run)
            now = dual.time_ns()
            _check(now < ns(deadline), "DEADLINE")
            root.mkdir(parents=True, exist_ok=True)
            existing = root / "case.json"
            saved = _read(existing)["body"] if existing.exists() else None
            scheduled = self._scheduled(events, run, write=saved is None, veto=veto)
            plans, locks, readers, cohorts = {}, {}, {}, {}
            for slot in SLOTS:
                prefix = self._history(events, slot)
                cohort = dict(
                    schema=VERSION,
                    session=run.session(slot),
                    authority="NONE",
                    previous=[
                        dict(case=e["case"], plan=e["next_plan"])
                        for e in events
                        if e["slot"] == slot and e["kind"] == "CLOSED"
                    ],
                )
                cohorts[str(slot)] = cohort
                readers[str(slot)] = None
                if prefix:
                    row = dual._history(prefix, slot)[-1]
                    _check(ns(row["frozen_at"]) < now, "IMMATURE")
                    model = a._read_plan(prefix[-1][1], row["next_plan"])["model"]
                    _check(dg(model) == row["model_after"], "MODEL")
                    readers[str(slot)] = dict(
                        baseline=model["baseline"],
                        cells=model["by_context"],
                        plan=row["next_plan"],
                        model=row["model_after"],
                        next_question=row["next_question"],
                        count=row["n_after"],
                        scope=dg(row["scope"]),
                        authority="NONE",
                    )
                locks[str(slot)] = (
                    dual.meta._lock(
                        prefix,
                        bundle,
                        bundle_pin,
                        run,
                        saved["locks"][str(slot)]["body"]["issued_ns"] if saved else None,
                    )
                    if len(prefix) >= 2
                    else None
                )
                if slot in (1, 2) and scheduled is None:
                    file = root / f"plan-{slot}.json"
                    plans[str(slot)] = (
                        dual.freeze(root, run, slot, prefix, veto=veto)["sha256"]
                        if file.exists()
                        else None
                    )
            reservation = root / "reservation.json"
            if scheduled is not None:
                plans = scheduled["plans"]
            elif reservation.exists() or any(plans.values()):
                _check(
                    _read(reservation)
                    == dict(
                        run=run.identity(),
                        attempt=run.attempt,
                        head=dg(events[-1]) if events else self.trusted,
                        plans={k: v for k, v in plans.items() if v},
                        authority="NONE",
                    ),
                    "RESERVATION",
                )
            bound = dual.bind(
                root, run, bundle, bundle_pin=bundle_pin, plans=plans, locks=locks, veto=veto
            )
            for cohort in cohorts.values():
                dual._save(a.core._safe(self.root, "prefix/" + cohort["session"] + ".json"), cohort)
            _check(dual.time_ns() < ns(deadline), "DEADLINE")
            return self._append(
                events,
                run,
                "BEGIN",
                3,
                run_id=run.id,
                bundle=bundle_pin,
                binding=bound["sha256"],
                deadline=deadline,
                readers=readers,
                cohorts={k: dg(v) for k, v in cohorts.items()},
                **({"scheduled": scheduled} if scheduled is not None else {}),
            )

    def _check_schedule(self, events, run, first, bound):
        saved = self._scheduled(events[: first["ordinal"]], run)
        _check(
            first.get("scheduled") == saved and (saved is None or saved["plans"] == bound["plans"]),
            "RESERVATION",
        )

    def _role(self, events, run, bundle, slot):
        _check(type(slot) is int and slot in SLOTS, "SLOT")
        active = self._current(events, run)
        first = active[0]
        bound = dual._bound(self._workspace(run), run, bundle, first["binding"])
        _check(bound["bundle"] == first["bundle"], "BUNDLE")
        self._check_schedule(events, run, first, bound)
        prefix = self._history(events[: first["ordinal"]], slot)
        cohort = _read(self.root / "prefix" / (run.session(slot) + ".json"))
        _check(dg(cohort) == first["cohorts"][str(slot)], "COHORT")
        own = [e for e in active if e["slot"] == slot]
        return first, bound, prefix, own

    def ask(self, run, bundle, slot, *, scope, decision, decision_at, original, veto):
        """Seal the forecast from the previous session before receiving any outcome."""
        with self._locked(veto) as (origin, events):
            first, _, prefix, own = self._role(events, run, bundle, slot)
            _check(
                scope["slot"] == slot
                and all(scope[k] == v for k, v in origin["scope"].items())
                and first["at"] < ns(decision_at),
                "SCOPE",
            )
            previous = None
            if prefix:
                last = dual._history(prefix, slot)[-1]
                _check(last["scope"] == scope and ns(last["frozen_at"]) < first["at"], "PREFIX")
                reader = first["readers"][str(slot)]
                _check(
                    reader["scope"] == dg(scope)
                    and reader["plan"] == last["next_plan"]
                    and reader["model"] == last["model_after"]
                    and reader["count"] == last["n_after"]
                    and reader["next_question"] == last["next_question"],
                    "FROZEN_READER",
                )
                previous = (prefix[-1][1], reader["plan"])
            now = dual.time_ns()
            if not own:
                session = a.core._safe(self.sources, run.session(slot))
                _check(not session.exists() or not any(session.iterdir()), "OUTCOME_PRESENT")
            q = a.pending(
                scope=scope,
                session=run.session(slot),
                decision=decision,
                decision_at=decision_at,
                original=original,
                issued_at=own[0]["question"]["issued_at"] if own else _utc(now),
                deadline=first["deadline"],
                role="development",
                previous=previous,
            )
            if prefix:
                body = q["body"]
                cell = reader["cells"].get(dg(body["context"])) if body["context"] else None
                _check(body["probability"] == (cell["probability"] if cell else None), "ESTIMATE")
            if own:
                _check(
                    own[0]["kind"] == "PENDING" and dg(own[0]["question"]) == q["sha256"], "RETRY"
                )
                return own[0]
            return self._append(
                events, run, "PENDING", slot, question=q["body"], reader=first["readers"][str(slot)]
            )

    def poll(self, run, bundle, slot, *, veto):
        """Consume exactly one native admission matching the question. No selection by label."""
        with self._locked(veto) as (_, events):
            first, bound, prefix, own = self._role(events, run, bundle, slot)
            if own and own[-1]["kind"] in ("CLOSED", "EXPIRED"):
                self._verify(events, run, bundle, slot, first, bound, prefix, own, veto)
                return own[-1]
            now = dual.time_ns()
            question = own[0]["question"] if own else None
            folder = a.core._safe(self.sources, run.session(slot))
            cases = []
            for path in folder.glob("*/admitted.json"):
                packet = _read(path)
                if question and packet["binding"]["decision"] == question["decision"]:
                    cases.append(path.parent)
            _check(len(cases) <= 1, "AMBIGUOUS")
            if not cases or not (cases[0] / "research/core/forward.json").is_file():
                if now <= ns(first["deadline"]):
                    return dict(kind="PENDING" if question else "WAITING", authority="NONE")
                return self._append(
                    events,
                    run,
                    "EXPIRED",
                    slot,
                    value=None,
                    reason="INCOMPLETE_ARCHIVE"
                    if cases
                    else ("NO_RETURN" if question else "NO_QUESTION"),
                    question=dg(question) if question else None,
                )
            case = cases[0]
            work = case / "research"
            pin = a.archive_pin(case, work)
            proof = a.audit(case, work, trusted=pin)["body"]
            sample = proof["sample"]
            _check(
                proof["status"] == "VERIFIED"
                and sample["scope"] == question["scope"]
                and sample["decision"] == question["decision"]
                and sample["case"] == case.relative_to(self.sources).as_posix()
                and ns(sample["decision_at"]) == ns(question["decision_at"])
                and own[0]["at"] < ns(sample["known_at"]) <= ns(question["deadline"])
                and ns(_read(work / "core/forward.json")["frozen_at"]) <= now,
                "RETURN",
            )
            b = _read(case / "admitted.json")["binding"]
            if slot in (1, 4):
                start = _read(work / "core/observation.json")["outcome"]["horizon_start"]
            else:
                start = _read(a._folder(case, b) / "measurement.json")["fill_bindings"][0][
                    "fill_event_at_utc"
                ]
            _check(own[0]["at"] <= ns(start), "LATE_QUESTION")
            # The question is already committed outside the case before its answer.
            # Only now does the native owner know the review key of the episode.
            dual._save(case / "pending.json", question)
            entries = [*prefix, (case, work, dg(question), pin)]
            root = self._workspace(run)
            key = first["binding"]
            regular = dual.regular(root, run, bundle, slot, entries, trusted=key, veto=veto)
            receipt = regular["sha256"]
            row = regular["body"]["lineage"][-1]
            forecast = comparison = None
            if bound["locks"][str(slot)] is not None:
                forecast = dual.forecast(
                    root, run, bundle, slot, entries, trusted=key, receipt_pin=receipt, veto=veto
                )
            if slot in dual.PAIRS:
                control = self._control(events, first, bound, slot)
                comparison = dual.review(
                    root,
                    run,
                    bundle,
                    slot,
                    entries,
                    control,
                    trusted=key,
                    receipt_pin=receipt,
                    veto=veto,
                )["sha256"]
            return self._append(
                events,
                run,
                "CLOSED",
                slot,
                case=sample["case"],
                source=pin,
                run_id=run.id,
                binding=key,
                question=dg(question),
                regular=receipt,
                forecast=forecast,
                comparison=comparison,
                probability=question["probability"],
                measurement=proof["measurement"],
                next_plan=row["next_plan"],
                model=row["model_after"],
                n=row["n_after"],
                included=row["included"],
                value=row["value"],
                action=proof["action"],
            )

    def _control(self, events, first, bound, slot):
        reference = dual.PAIRS[slot]
        if bound["plans"][str(reference)] is None:
            return []
        return self._history(events[: first["ordinal"]], reference)

    def _verify(self, events, run, bundle, slot, first, bound, prefix, own, veto):
        last = own[-1]
        if last["kind"] == "EXPIRED":
            _check(last["at"] > ns(first["deadline"]), "EXPIRY")
            return
        _check(len(own) == 2 and dg(own[0]["question"]) == last["question"], "QUESTION")
        case = a.core._safe(self.sources, last["case"])
        entries = [*prefix, (case, case / "research", last["question"], last["source"])]
        root = self._workspace(run)
        args = dict(trusted=first["binding"], receipt_pin=last["regular"], veto=veto)
        dual.reopen(
            root,
            run,
            bundle,
            slot,
            entries,
            **args,
            comparison_pin=last["comparison"],
            prefix=self._control(events, first, bound, slot) if last["comparison"] else (),
        )
        if last["forecast"] is not None:
            _check(
                dual.forecast(root, run, bundle, slot, entries, **args) == last["forecast"],
                "FORECAST",
            )

    def reopen(self, run, bundle, slot, *, veto):
        """Cold read only, including earlier generations. No synthetic replacement on loss."""
        with self._locked(veto, readonly=True) as (_, events):
            dual._run(run)
            past = [i for i, e in enumerate(events) if e["run"] == run.identity()]
            _check(past, "GENERATION")
            records = events[: past[-1] + 1]
            first, bound, prefix, own = self._role(records, run, bundle, slot)
            _check(own and own[-1]["kind"] in ("CLOSED", "EXPIRED"), "OPEN")
            self._verify(records, run, bundle, slot, first, bound, prefix, own, veto)
            return own[-1]
