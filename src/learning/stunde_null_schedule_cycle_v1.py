"""One prospective schedule cycle. No service entry point or authorization issuer."""

import json
from collections.abc import Callable
from pathlib import Path
from copy import deepcopy
from dataclasses import dataclass, replace

from src.experiments import scheduled_contract_v1 as products
from src.learning import stunde_null_schedule_v1 as schedule
from src.learning import stunde_null_schedule_roles_v1 as roles

h = schedule.bridge
NS = schedule.master.replies.NS


@dataclass(frozen=True)
class ScheduledPublic:
    """Resolve (run, sealed request) to the independent Receiver or None while pending."""

    resolve: Callable


@dataclass(frozen=True)
class Readers:
    """External owners supply facts, never a replacement for the learning pipeline."""

    get: Callable
    episode: Callable | roles.FiveRoles | ScheduledPublic
    review: Callable
    observe: Callable
    veto: Callable
    wait: Callable | None = None


@dataclass(frozen=True)
class JournalEpisode:
    """Read the selected episode and the separately mandated public 07a source."""

    public_root: Path
    plan: dict
    plan_pin: str
    receipt_pin: str
    approval: object
    veto: Callable

    def public_bundle(self, run):
        from src.learning import stunde_null_slot3_public_v1 as public

        intake = schedule._guard(self.veto)
        base, store = intake._research_paths()
        public_root = self.public_root
        other = public_root.parent / "scheduled-learning-v1"
        reserved = Path.home() / ".local/state/peak_trade"
        for root in (public_root, other):
            schedule._check(
                root.resolve() == root
                and root.is_dir()
                and all(
                    not schedule._identity(root).is_relative_to(schedule._identity(p))
                    and not schedule._identity(p).is_relative_to(schedule._identity(root))
                    for p in (base, store, reserved)
                ),
                "PUBLIC_COPY",
            )
        bundle = public.study_roles(
            public_root,
            run,
            self.plan,
            plan_pin=self.plan_pin,
            mode="LEARNING",
            cutoff_ns=h._now().value,
            receipt_pin=self.receipt_pin,
        )
        schedule._guard(self.veto)
        return bundle

    def learning_event(self, run, sessions, slot, *, deadline, decision=None):
        """Explicit offline event. Bind public history before deciding, then ask or poll."""
        from src.learning.stunde_null_session_v1 import Sessions

        intake = schedule._guard(self.veto)
        schedule._check(
            type(sessions) is Sessions
            and type(slot) is int
            and slot in (1, 2, 3, 4, 5)
            and (decision is None or (slot != 3 and type(decision) is dict))
            and intake._research_copy.get() is not None
            and intake._research_paths()[1] == sessions.sources,
            "SESSION_COPY",
        )
        bundle = self.public_bundle(run)
        schedule._guard(self.veto)
        first = sessions.begin(
            run, bundle, bundle_pin=bundle["sha256"], deadline=deadline, veto=self.veto()
        )
        if slot == 3:
            return first
        if decision is not None:
            return sessions.ask(run, bundle, slot, veto=self.veto(), **decision)
        return sessions.poll(run, bundle, slot, veto=self.veto())

    def __call__(self, run, slot):
        intake = schedule._guard(self.veto)
        base, _ = intake._research_paths()
        if schedule._receiver(intake).job(run, slot)["state"] != "RETURNED":
            return None
        report = intake.review.prepare(base, run.sha, self.approval, run)
        schedule._guard(self.veto)
        row = report["slots"][str(slot)]
        schedule._check(
            report["run_id"] == run.id
            and report["revision"] == run.sha
            and report["authority"] == "NONE"
            and report["slots"]["3"]["status"] == "NOT_REQUESTED"
            and row["status"] in ("O4_PENDING", "O4_DUE_UNVERIFIED", "CLOSED_EPISODES_FOR_REVIEW"),
            "SLOT_REVIEW",
        )
        bundle = self.public_bundle(run)
        return row, bundle, bundle["sha256"]


def minute_reader(read_page, veto):
    """Adapt a supplied public byte reader. No implicit transport or historic fallback."""
    from scripts.ops import scheduled_research_market_data_v1 as market

    def observe(*, native, underlying, close):
        pages = {}
        for name, (endpoint, _) in market.SERIES.items():
            schedule._guard(veto)
            t = h._utc(close)
            schedule._check(t <= h._now() < t + h.MINUTE, "PAGE_CLOCK")
            instrument = underlying if name == "index" else native
            params = dict(instId=instrument, limit="100", after=str(t.value // 1_000_000))
            if name != "funding":
                params["bar"] = "1m"
            data = read_page(endpoint, dict(params))
            schedule._guard(veto)
            schedule._check(type(data) is bytes and t <= h._now() < t + h.MINUTE, "PAGE")
            pages[name] = dict(endpoint=endpoint, instId=instrument, body=data.decode("utf8"))
            if name != "funding":
                pages[name]["bar"] = "1m"
        return pages

    return observe


def _receipt(db, run, slot):
    """01a uses the first journal observation and the last confirmed state separately."""
    with db.transaction() as con:
        job = db._verify(con, run)[slot]
        events = [
            dict(e)
            for e in con.execute(
                "SELECT * FROM events WHERE run=? AND slot=? ORDER BY rowid", (run.id, slot)
            )
        ]
    if job["state"] != "RETURNED":
        return None
    previous = "QUEUED"
    for event in events:
        schedule._check(
            event["state"] in schedule.journal.TRANSITIONS.get(previous, ()), "JOURNAL_TRANSITION"
        )
        previous = event["state"]
    schedule._check(
        events
        and events[-1]["state"] == job["state"]
        and events[-1]["at"] == job["updated"]
        and events[-1]["reason"] == job["reason"]
        and all(a["at"] <= b["at"] for a, b in zip(events, events[1:])),
        "JOURNAL_HISTORY",
    )
    return dict(
        run=run.id,
        slot=slot,
        identity=run.identity(),
        attempt=run.attempt,
        session=run.session(slot),
        role=schedule.journal.ROLES[slot],
        known_ns=round(events[0]["at"] * NS),
        last_ns=round(job["updated"] * NS),
        state=job["state"],
        evidence=schedule.dg([job, events]),
    )


def _proof(source, receipts, bundle, bundle_pin, as_of, cohort):
    data = schedule.read(source["evidence"], source["trusted"])
    obs = schedule.read(data["observations"], data["observations"]["sha256"])
    data["observations"] = schedule.sealed(dict(obs, receipts=receipts, as_of=as_of))
    if cohort:
        data["role_returns"] = cohort["complete"]
    evidence = schedule.sealed(dict(data, bundle=bundle))
    return dict(source, evidence=evidence, trusted=evidence["sha256"], bundle_pin=bundle_pin)


def _fixed_observer(design, design_pin, proof, observe):
    """Bind every request in A and B to the original public choice, including after restart."""
    d = schedule._read(design, design_pin)
    facts = schedule.read(proof["evidence"], proof["trusted"])
    bundle = schedule.read(facts["bundle"], proof["bundle_pin"])
    shared = schedule.read(bundle["shared"], bundle["shared"]["sha256"])
    scope = shared["question"]["scope"]
    contract = scope["native"]
    schedule._check(
        (scope["instrument"], contract) == (d["instrument"], d["native"])
        and shared["receipt"] == facts["role_returns"]["public"],
        "ORIGINAL_CHOICE",
    )
    product = products.slot(contract)
    index = product.index_id

    def read_minute(*, native, underlying, close):
        schedule._check((native, underlying) == (contract, index), "INSTRUMENT_CHANGE")
        products.verify(
            product,
            d.get("xperp"),
            h._utc(close).value - schedule.MIN,
            h._utc(close).value + schedule.MIN,
        )
        pages = observe(native=contract, underlying=index, close=close)
        if "xperp" in d:
            rows = json.loads(pages["ohlcv"]["body"])["data"]
            [candle] = [
                row
                for row in rows
                if int(row[0]) == (h._utc(close).value - schedule.MIN) // 1_000_000
            ]
            products.check_volume(d["xperp"], [candle])
        return pages

    return read_minute


def _ticket(design, design_pin, back, approval, readers):
    """Reconstruct the only admissible instruction from the independent attestations."""
    facts = back["realization"]["body"]
    mandate = schedule.read(approval["mandate"], approval["mandate_pin"])
    review = schedule.read(approval["preflight"], approval["preflight_pin"])
    instruction = dict(
        chain=facts["chain"],
        experiment_id=facts["experiment"],
        first_close=mandate["first_close"],
        tolerance=mandate["tolerance"],
    )
    reg = dict(
        instruction=instruction,
        trusted=schedule.dg(instruction),
        study=approval["study"],
        answers=back["answers"],
        preflight=approval["preflight"],
        preflight_pin=approval["preflight_pin"],
        design=design,
        design_pin=design_pin,
    )
    schedule._check(
        review["status"] == "PASS"
        and review["instruction"] == reg["trusted"]
        and review["realization"] == back["realization"]["sha256"]
        and review["answers"] == back["answers"]["sha256"]
        and review["question"] == back["question"]
        and review["study"] == approval["study"]["sha256"]
        and mandate["parent"] == h.schedule_parent(reg, back["proof"]),
        "INDEPENDENT_REVIEW",
    )
    observe = readers.observe
    if isinstance(readers.episode, roles.FiveRoles):
        observe = _fixed_observer(design, design_pin, back["proof"], observe)
    handoff = h.Handoff(
        approval["mandate"],
        approval["mandate_pin"],
        approval["search"],
        observe,
        readers.veto,
    )
    h._guard(handoff)
    return dict(registration=reg, proof=back["proof"], handoff=handoff)


def _result(status, **details):
    return dict(status=status, **details, **h.LIMITS)


def _step(design, design_pin, signal, readers, *, closed=None, windows=False):
    d = schedule._read(design, design_pin)
    intake = schedule._guard(readers.veto)
    run, _, _, _ = schedule._signal(design, design_pin, signal["proof"])
    slot = d["slot"]
    db = schedule._receiver(intake)
    group = readers.episode
    cohort = None
    if isinstance(group, roles.FiveRoles):
        schedule._check(type(group.source) is JournalEpisode, "PUBLIC_OWNER")
        intake._require_current_receiver(run.sha)
        if closed is None:
            cohort = roles.collect(group, run, design, signal, db, readers.veto, _receipt)
        else:
            cohort = closed
            roles.confirm(cohort, db, run, _receipt)
        if cohort["status"] != "ROLES_RECEIVED":
            return cohort
        response = cohort["row"], cohort["bundle"], cohort["bundle"]["sha256"]
    else:
        schedule._check(not h._safe(db.root, f"s4-roles/{run.id}").exists(), "ROLE_DOWNGRADE")
        response = group(run, slot)
    schedule._guard(readers.veto)
    receipt = _receipt(db, run, slot)
    if receipt is None:
        return _result("NO_RETURN", run=run.id, slot=slot, job=db.job(run, slot)["state"])
    if response is None:
        return _result("WAIT_EPISODE", run=run.id, slot=slot)
    row, bundle, bundle_pin = deepcopy(response)
    (item,) = row["episodes"] if slot in (2, 5) else [row]
    decision = schedule.master.candidate._ns(item["decision_at"])
    if receipt["last_ns"] > (h._now().value // NS) * NS:
        return _result("WAIT_JOURNAL", run=run.id, slot=slot)
    receipts = cohort["receipts"] if cohort else [receipt]
    proof = _proof(signal["proof"], receipts, bundle, bundle_pin, h._now().value // NS, cohort)
    _, delivery, _, _ = schedule._signal(design, design_pin, proof)
    if cohort:
        observed = {
            r["slot"]: r["receipt"]
            for r in delivery["body"]["rows"]
            if r["term"] == signal["receipt"]["body"]["term"] and r["status"] == "OBSERVED"
        }
        schedule._check(
            observed == {r["slot"]: r for r in receipts} and observed[slot] == receipt,
            "ROLE_DELIVERY",
        )
    (entry,) = [
        r
        for r in delivery["body"]["rows"]
        if r["slot"] == slot and r["term"] == proof["evidence"]["body"]["term"]
    ]
    schedule._check(
        entry["status"] == "OBSERVED"
        and entry["receipt"] == receipt
        and signal["receipt"]["body"]["received_ns"] <= receipt["known_ns"] <= decision
        and row["surface"] == schedule.journal.SURFACES[slot]
        and row["job_state"] == "RETURNED"
        and row["session"] == run.session(slot)
        and row["native"] == d["native"]
        and row["instrument"] == d["instrument"]
        and schedule.pin(item["review_key"])
        and schedule.pin(row["initial_selection"])
        and bundle["body"]["mode"] == "LEARNING"
        and bundle["body"]["shared"]["body"]["known_ns"] >= run.created * NS,
        "EPISODE",
    )
    scope = dict(
        native=d["native"],
        instrument=d["instrument"],
        slot=slot,
        surface=schedule.journal.SURFACES[slot],
        git_sha=run.sha,
    )
    schedule.master.roles._roles(bundle, bundle_pin, run, scope, decision)
    intake._require_current_receiver(run.sha)
    schedule._guard(readers.veto)
    root = intake._case_path(run, slot, item)
    # A single calendar claim must not fan out into two different measurement episodes.
    claim = h._safe(db.root, f"s4-cycles/{run.id}.json")
    binding = dict(
        signal=signal["receipt"]["sha256"],
        episode=item["review_key"],
        selection=row["initial_selection"],
        bundle=bundle_pin,
        journal=receipt["evidence"],
        authority="NONE",
    )
    if cohort:
        binding["roles"] = schedule.dg(cohort["complete"])
    schedule.publish_v1(claim, binding)
    schedule._check(schedule.read_v1(claim) == binding, "EPISODE_CHANGED")
    if not h._safe(root, "admitted.json").exists():
        (admission,) = intake._slot(run, slot, row)
        if admission["status"] != "ADMITTED_OFFLINE_ONLY":
            if admission["status"] == "BLOCKED":
                return _result("BLOCKED", reason="ADMISSION_EFFECT_UNVERIFIED")
            return _result(admission["status"], admission=admission)
    args = dict(design=design, design_pin=design_pin, proof=proof, veto=readers.veto)
    work = h._safe(root, "research")
    cursor = h._safe(work, "s4-schedule/review-input.json")
    resolved = (
        schedule.read_v1(h._safe(work, "s4-schedule/realization.json"))
        if cursor.exists()
        or (closed is not None and h._safe(work, "s4-schedule/realization.json").exists())
        else schedule.research(row, **args)
    )
    if "body" not in resolved:
        if (
            resolved["status"] in (*schedule.STOPPED_RESEARCH, "WAIT_RESEARCH_SOURCE")
            or "obstruction" in resolved
        ):
            return dict(resolved, **h.LIMITS)
        return _result(resolved["status"], research=resolved)
    facts = resolved["body"]
    if (
        closed is None
        and facts["decision"]["status"] != schedule.master.candidate.decisions.AWAITING
    ):
        return _result("HOLD_RESEARCH", realization=resolved)

    # Freeze the 01b cut only once. Rebuild all facts on retry, including the journal.
    now = h._now().value // NS
    end = schedule.master.candidate._ns(schedule.read_v1(work / "completion-clock.json")["end"])
    if end > now * NS and readers.wait is not None:
        schedule._guard(readers.veto)
        readers.wait(h._now().ceil("s"))
        schedule._guard(readers.veto)
        now = h._now().value // NS
    if end > now * NS:
        return _result("WAIT_READBACK", end_ns=end)
    cutoff = schedule.read_v1(cursor)["as_of"] if cursor.exists() else now
    args["proof"] = _proof(signal["proof"], receipts, bundle, bundle_pin, cutoff, cohort)
    back = schedule.readback(row, **args)
    schedule._check(back["realization"] == resolved, "REALIZATION_CHANGED")
    record = dict(
        as_of=cutoff,
        realization=resolved["sha256"],
        evidence=back["proof"]["trusted"],
        answers=back["answers"]["sha256"],
        question=back["question"],
        authority="NONE",
    )
    schedule._guard(readers.veto)
    schedule.publish_v1(cursor, record)
    schedule._check(schedule.read_v1(cursor) == record, "REVIEW_CHANGED")
    approval = readers.review(deepcopy(back))
    schedule._guard(readers.veto)
    if approval is None:
        return _result("WAIT_REVIEW", request=record)
    if closed is not None:
        # Stop at the verdict unless the caller explicitly requested both prospective windows.
        roles.confirm(closed, db, run, _receipt)
        schedule._check(
            schedule.read_v1(claim) == binding
            and schedule.read_v1(cursor) == record
            and approval["status"] in ("HOLD_RESEARCH", "REVIEWED_CANDIDATE", "EXPIRED")
            and approval["realization"] == record["realization"]
            and approval["complete"] == schedule.dg(closed["complete"])
            and approval["authority"] == "NONE",
            "REVIEW_CHANGED",
        )
        if not windows or approval["status"] != "REVIEWED_CANDIDATE":
            return approval
        approval = approval["approval"]
    ticket = _ticket(design, design_pin, back, deepcopy(approval), readers)

    def confirm():
        schedule._guard(readers.veto)
        intake._require_current_receiver(run.sha)
        if cohort:
            roles.confirm(cohort, db, run, _receipt)
        schedule._check(
            _receipt(db, run, slot) == receipt and schedule.read_v1(claim) == binding,
            "JOURNAL_CHANGED",
        )
        schedule._guard(readers.veto)

    wait = readers.wait

    def advance(due):
        schedule._guard(readers.veto)
        assert wait is not None
        wait(due)
        confirm()

    confirm()
    result = schedule.drive(row, ticket, wait=advance if wait is not None else None)
    schedule._guard(readers.veto)
    state = result.get("research_decision", {}).get("candidate_handoff")
    if state is None:
        return _result(result["status"], research=result)
    if state["status"] != "MEASURED":
        return state
    confirm()
    lineage = schedule.read_v1(h._safe(work, "stunde-null-handoff/lineage.json"))
    trace = schedule.read(lineage, state["lineage"])
    schedule._check(
        trace["mandate"] == ticket["handoff"].trusted
        and trace["slot"] == slot
        and trace["native"] == d["native"]
        and trace["roles"] == bundle_pin
        and trace["routes"]["FG-26-OPT"]["measurement"] == schedule.dg(state["measurement"]),
        "LINEAGE",
    )
    final = dict(
        run=run.identity(),
        attempt=run.attempt,
        slot=slot,
        native=d["native"],
        design=design_pin,
        signal=signal["receipt"]["sha256"],
        journal=receipt["evidence"],
        bundle=bundle_pin,
        admission=schedule.dg(schedule.read_v1(root / "admitted.json")),
        review_input=record,
        preflight=approval["preflight_pin"],
        mandate=ticket["handoff"].trusted,
        lineage=state["lineage"],
        measurement=schedule.dg(state["measurement"]),
        **h.LIMITS,
    )
    if cohort:
        rebuilt = roles.collect(group, run, design, signal, db, readers.veto, _receipt)
        schedule._check(rebuilt == cohort, "ROLE_REPLAY")
        confirm()
        final["roles"] = binding["roles"]
    path = h._safe(work, "s4-schedule/cycle.json")
    schedule._guard(readers.veto)
    schedule.publish_v1(path, final)
    schedule._check(schedule.read_v1(path) == final, "CYCLE_CHANGED")
    schedule._guard(readers.veto)
    return dict(state, cycle=schedule.sealed(final))


def _appointment(path, readers):
    """Read either the original route or a prospectively booked public handoff."""
    saved = schedule.read_v1(path)
    booked = saved.pop("public_booked_ns", None)
    deferred = isinstance(readers.episode, ScheduledPublic)
    schedule._check((booked is not None) == deferred, "CALENDAR_ROUTE")
    if deferred:
        d = schedule._read(saved["design"], saved["design_pin"])
        cal = schedule.read(saved["calendar"], saved["calendar_pin"])
        schedule._check(
            schedule.stamp(booked)
            and d["frozen_ns"] <= cal["issued"] * NS <= booked < d["development_ns"]
            and booked <= h._now().value,
            "PUBLIC_BOOKING",
        )
    return saved


def _first_events(review, db, run, received, until, slots=roles._slots):
    """A queued row alone is not the first event consumed by 01a."""
    rows, deadline = review._snapshot(db, run, exact_attempt=True)
    limit = min(until, deadline, run.created + schedule.journal.RECEIVER_MAX_AGE_S) * NS
    now = h._now().value
    schedule._check(received <= now and received < limit, "SIGNAL_WINDOW")
    for slot in slots:
        events = rows[slot]["events"]
        if events:
            first = round(events[0]["at"] * NS)
            schedule._check(received <= first <= now and first < limit, "FIRST_OBSERVATION")
        else:
            schedule._check(rows[slot]["state"] == "QUEUED" and now < limit, "MISSING_OBSERVATION")
    return limit


def _public_step(path, appointment, signal, readers, *, verify_returns=None):
    """The public owner may arrive later. Never infer its receipt from the local files."""
    from src.learning.stunde_null_schedule_receiver_v1 import Receiver

    intake = schedule._guard(readers.veto)
    run, _, _, d = schedule._signal(
        appointment["design"], appointment["design_pin"], signal["proof"]
    )
    db = schedule._receiver(intake)
    received = signal["receipt"]["body"]["received_ns"]
    until = appointment["calendar"]["body"]["until"]
    limit = _first_events(intake.review, db, run, received, until)
    intake._require_current_receiver(run.sha)
    root = h._safe(path.parent, appointment["term"])
    dispatch = h._safe(db.root, f"s4-roles/{run.id}/dispatch.json")
    request_path = h._safe(root, "request.json")
    link_path = h._safe(root, "public.json")
    schedule._check(
        not (link_path.exists() or dispatch.exists()) or request_path.exists(),
        "PUBLIC_REQUEST_LOST",
    )
    schedule._check(not dispatch.exists() or link_path.exists(), "PUBLIC_LINK_LOST")
    request = dict(
        schema="schedule_public_request.v1",
        appointment=schedule.dg(schedule.read_v1(path)),
        term=appointment["term"],
        design=appointment["design_pin"],
        calendar=appointment["calendar_pin"],
        baseline=appointment["baseline"],
        signal=signal["receipt"]["sha256"],
        run=run.identity(),
        attempt=run.attempt,
        received_ns=received,
        first_before_ns=limit,
        instrument=d["instrument"],
        native=d["native"],
        slot=d["slot"],
        comparison=d["criteria"]["comparison"],
        authority="NONE",
    )
    roles._save(root, request_path.name, request, readers.veto)
    worker = readers.episode.resolve(run, schedule.sealed(deepcopy(request)))
    schedule._guard(readers.veto)
    schedule._check(
        _appointment(path, readers) == appointment
        and schedule.dg(schedule.read_v1(path)) == request["appointment"]
        and schedule.read_v1(request_path) == request,
        "PUBLIC_REQUEST_CHANGED",
    )
    _first_events(intake.review, db, run, received, until)
    if worker is None:
        schedule._check(not link_path.exists() and not dispatch.exists(), "PUBLIC_SOURCE_LOST")
        schedule._check(
            h._now().value < (run.created + schedule.journal.RECEIVER_MAX_AGE_S) * NS,
            "PUBLIC_EXPIRED",
        )
        return _result("WAIT_PUBLIC", run=run.id, request=schedule.sealed(request))
    schedule._check(
        type(worker) is Receiver and worker.run == run and type(worker.source) is JournalEpisode,
        "PUBLIC_RECEIVER",
    )
    source = worker.source
    bundle = source.public_bundle(run)
    # The GitHub identity string does not include the attempt number.
    public_db = schedule.journal.Journal(source.public_root / "receiver")
    intake.review._snapshot(public_db, run, exact_attempt=True)
    shared = bundle["body"]["shared"]["body"]
    scope = shared["question"]["scope"]
    plan = schedule.read(source.plan, source.plan_pin)
    now = h._now().value
    linked = schedule.read_v1(link_path)["linked_ns"] if link_path.exists() else now
    schedule._check(
        scope["run"] == run.identity()
        and scope["revision"] == d["revision"]
        and (scope["instrument"], scope["native"]) == (d["instrument"], d["native"])
        and shared["comparison"] == request["comparison"]
        and shared["plan"] == source.plan_pin
        and shared["receipt"] == source.receipt_pin
        and "generation" in plan
        and schedule.stamp(linked)
        and run.created * NS <= plan["frozen_ns"] < shared["known_ns"] < shared["cutoff_ns"]
        and max(received, shared["cutoff_ns"]) <= linked <= now
        and linked / NS < scope["ends"],
        "PUBLIC_APPOINTMENT",
    )
    link = dict(
        request=schedule.dg(request),
        plan=source.plan_pin,
        receipt=source.receipt_pin,
        bundle=bundle["sha256"],
        generation=scope["generation"],
        selection=scope["selection"],
        frozen_ns=plan["frozen_ns"],
        known_ns=shared["known_ns"],
        cutoff_ns=shared["cutoff_ns"],
        linked_ns=linked,
        authority="NONE",
    )
    roles._save(root, link_path.name, link, readers.veto)
    linked_signal = dict(signal, public_link=schedule.sealed(link))
    if verify_returns is None:
        result = _step(
            appointment["design"],
            appointment["design_pin"],
            linked_signal,
            replace(readers, episode=worker.group()),
        )
    else:
        # The independent response owner stops before any research claim or window.
        result = roles.collect(
            worker.group(),
            run,
            appointment["design"],
            linked_signal,
            db,
            readers.veto,
            _receipt,
            verify_returns=verify_returns,
        )
        if result["status"] == "ROLES_RECEIVED":
            roles.confirm(result, db, run, _receipt)
    schedule._guard(readers.veto)
    issued = schedule.read_v1(dispatch)
    schedule._check(
        issued["public_link"] == schedule.dg(link)
        and issued["bundle"] == link["bundle"]
        and issued["signal"] == request["signal"]
        and issued["public_receipt"] == link["receipt"]
        and issued["issued_ns"] >= linked
        and schedule.read_v1(link_path) == link
        and schedule.read_v1(request_path) == request
        and schedule.dg(schedule.read_v1(path)) == request["appointment"],
        "PUBLIC_DISPATCH",
    )
    _first_events(intake.review, db, run, received, until)
    return result


def run_cycle(
    receiver, learning, *, design, design_pin, calendar, calendar_pin, baseline, term, readers
):
    """From verified schedule to one measured successor, only in a prepared copy."""
    with schedule.offline_copy(receiver, learning):
        schedule._guard(readers.veto)
        design, calendar = deepcopy((design, calendar))
        d = schedule._read(design, design_pin)
        schedule._check(schedule.pin(term), "TERM")
        path = h._safe(receiver, f"s4-calendar/{term}.json")
        appointment = dict(
            design=design,
            design_pin=design_pin,
            calendar=calendar,
            calendar_pin=calendar_pin,
            baseline=baseline,
            term=term,
        )
        deferred = isinstance(readers.episode, ScheduledPublic)
        if path.exists() or deferred:
            schedule._check(_appointment(path, readers) == appointment, "APPOINTMENT_CHANGED")
        if h._now().value < d["due"] * NS:
            return _result("WAIT_SIGNAL", due=d["due"])
        if deferred and h._now().value >= calendar["body"]["until"] * NS:
            schedule._check(h._safe(path.parent, f"{term}/request.json").exists(), "PUBLIC_EXPIRED")
        signal = schedule.collect(
            design,
            design_pin=design_pin,
            calendar=calendar,
            calendar_pin=calendar_pin,
            baseline=baseline,
            term=term,
            get=readers.get,
            veto=readers.veto,
        )
        if deferred:
            return _public_step(path, appointment, signal, readers)
        return _step(design, design_pin, signal, readers)


def _validate_booking(design, booking, now):
    """Use the original admission instant when checking an already published appointment."""
    schedule._check(
        set(booking) == {"calendar", "calendar_pin", "baseline", "term", "design_pin"},
        "BOOKING",
    )
    d = schedule._read(design, booking["design_pin"])
    cal = schedule.read(booking["calendar"], booking["calendar_pin"])
    matching = [t for t in cal["terms"] if t["id"] == booking["term"]]
    schedule._check(
        len(matching) == 1
        and matching[0]["revision"] == d["revision"]
        and matching[0]["mode"] == "schedule"
        and matching[0]["duty"] == "REQUIRED"
        and matching[0]["due"] == d["due"]
        and cal["mandate"] == booking["design_pin"]
        and sorted(cal["slots"]) == sorted(schedule.journal.SURFACES)
        and d["frozen_ns"] <= cal["issued"] * NS <= now < d["development_ns"],
        "BOOKING",
    )
    empty = schedule.sealed(
        dict(calendar=booking["calendar_pin"], as_of=now // NS, sources=[], receipts=[])
    )
    schedule.master.start.reconcile(
        booking["calendar"],
        empty,
        trusted_calendar=booking["calendar_pin"],
        trusted_observations=empty["sha256"],
        baseline=booking["baseline"],
    )
    return d


def _publish_booking(receiver, design, booking, readers):
    """Same prospective admission for a fresh or independently confirmed pending design."""
    intake = schedule._guard(readers.veto)
    schedule._check(intake._research_paths()[0] == receiver, "COPY_SCOPE")
    now = h._now().value
    d = _validate_booking(design, booking, now)
    appointment = dict(design=design, **booking)
    path = h._safe(receiver, f"s4-calendar/{booking['term']}.json")
    schedule._guard(readers.veto)
    saved = appointment
    if isinstance(readers.episode, ScheduledPublic):
        booked = h._now().value
        schedule._check(now <= booked < d["development_ns"], "PUBLIC_BOOKING")
        saved = dict(appointment, public_booked_ns=booked)
    schedule.publish_v1(path, saved)
    schedule._check(schedule.read_v1(path) == saved, "CALENDAR_CHANGED")
    return appointment


def run_day(receiver, learning, *, terms, attest, await_signal, readers):
    """Start before development. External owners date the plan and notify availability."""
    with schedule.offline_copy(receiver, learning):
        schedule._guard(readers.veto)
        design = schedule.freeze(**deepcopy(terms))
        booking = deepcopy(attest(deepcopy(design)))
        schedule._guard(readers.veto)
        if booking is None:
            return _result("WAIT_CALENDAR", design=design)
        appointment = _publish_booking(receiver, design, booking, readers)
        d = design["body"]
        available = await_signal(d["due"], d["revision"])
        schedule._guard(readers.veto)
        if available is not True:
            return _result("WAIT_SIGNAL", due=d["due"])
    return run_cycle(receiver, learning, **appointment, readers=readers)
