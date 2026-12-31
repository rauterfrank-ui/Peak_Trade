"""Private 07a publication through four preparation requests, without session authority."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from hashlib import sha256
import os
from tempfile import NamedTemporaryFile

from src.experiments import scheduled_contract_v1 as products
from scripts.ops import offline_schedule_signal_v1 as signals
from scripts.ops import scheduled_learning_research_v1 as research
from scripts.ops.scheduled_test_slots_v1 import public_observation
from src.learning import stunde_null_slot3_public_v1 as public
from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    fsync_tree_v1,
)

s, h, cycle = signals.s, signals.h, signals.cycle
owner, intake = public.owner, signals.intake
_check = s._check


def _files(parent, gen):
    """Only this publication. Never traverse a second capture or a sibling run."""
    root = h._safe(parent, gen["folder"])
    files = {}
    for item in sorted(root.rglob("*")):
        _check(not item.is_symlink(), "PUBLIC_REDIRECT")
        if item.is_dir():
            continue
        path = owner.check_file(item)
        files[path.relative_to(root).as_posix()] = sha256(path.read_bytes()).hexdigest()
    _check(
        {"market-capture.json", "features.json", f"universe-acquisition-{gen['round']}.json"}
        <= files.keys(),
        "PUBLIC_FILES",
    )
    return files


def _transfer(source, target, gen, files, guard):
    """Pin every byte before publishing the locator last. Never replace existing input."""
    folder = gen["folder"]
    pointer = h._safe(target, "generation.json")
    published = pointer.exists()
    guard()
    _check(_files(source, gen) == files, "PUBLIC_ORIGINAL")
    if not published:
        for name, expected in files.items():
            raw = owner.check_file(h._safe(source, f"{folder}/{name}")).read_bytes()
            _check(sha256(raw).hexdigest() == expected, "PUBLIC_ORIGINAL")
            path = h._safe(target, f"{folder}/{name}")
            if not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                with NamedTemporaryFile(dir=path.parent) as temp:
                    temp.write(raw)
                    temp.flush()
                    os.fsync(temp.fileno())
                    os.link(temp.name, path)
            _check(owner.check_file(path).read_bytes() == raw, "PUBLIC_COPY_BYTES")
        fsync_tree_v1(target / folder)
    _check(_files(target, gen) == files, "PUBLIC_COPY_BYTES")
    _check(_files(source, gen) == files, "PUBLIC_ORIGINAL")
    guard()
    if not published:
        intake.host.immutable_json_v1(pointer, gen)
    _check(owner.testnet._read(pointer) == gen, "PUBLIC_POINTER")


def _generation(queue, run, supplied):
    """A four-lane host index can omit 3. Read the actual completed N5 selection."""
    _, args = owner.testnet._generation_sources(queue, run, supplied)
    paths = dict(zip(args[::2], args[1::2], strict=True))
    publication = owner.load_completed_selection_publication_v1(paths["--topology"])
    actual = publication["selection_digests"]
    _check(
        set(actual) == {f"LANE_{k}" for k in s.journal.ALL_SLOTS}
        and set(supplied.get("selections", {})) in (set(actual), set(actual) - {"LANE_3"})
        and all(
            actual.get(k) == v and k in actual for k, v in supplied.get("selections", {}).items()
        ),
        "PUBLIC_SELECTIONS",
    )
    return dict(supplied, selections=actual)


def published_inputs(base, run, key):
    """Read the public N5 producer's sealed response in the isolated request directory."""
    path = h._safe(base, f"s4-public/{key}/publication.json")
    return s.read_v1(owner.check_file(path)) if path.exists() else None


@dataclass(frozen=True)
class PublicHandoff:
    """Supply an original public N5 capture and an independent custody reader.

    provide(base, run, request) returns the bound N5 response or None. read_pin(request, stage)
    returns an independently retained digest or None. No candidate pin is passed to it.
    """

    inbox: signals.SignalIntake
    read_pin: Callable
    provide: Callable = published_inputs
    observe: Callable = public_observation.collect

    def _resolve(self, worker, paths, key, copy_pin, run, packet, waiting):
        base, store = paths[2:]
        q = s.read(packet, key)
        root = h._safe(base, f"s4-public/{key}")
        queue = s.journal.Journal(base / "receiver")
        source = h._safe(base, f"inputs/{run.id}")
        target = h._safe(worker.receiver, f"inputs/{run.id}")
        pointer = h._safe(source, "generation.json")
        choice_path = h._safe(root, "plan.json")
        receipt_path = h._safe(root, "receipt.json")
        link = h._safe(worker.receiver, f"s4-calendar/{q['term']}/public.json")
        scope_end = queue.deadline(run) * cycle.NS
        marks = {}

        def guard():
            worker._guard(run.sha)
            _check(os.environ.get("PEAK_TRADE_PAPER_ONLY") != "1", "PUBLIC_DISABLED")
            _check(link.exists() or h._now().value < scope_end, "PUBLIC_EXPIRED")
            owner._active(base)

        def confirm(stage, body):
            guard()
            pin = cycle.roles._save(root, stage + ".json", body, worker._veto)
            trusted = self.read_pin(key, stage)
            guard()
            _check(s.read_v1(h._safe(root, stage + ".json")) == body, "PUBLIC_CHANGED")
            proof = h._safe(root, stage + "-confirmed.json")
            if trusted is None:
                _check(not proof.exists() and not link.exists(), "PUBLIC_PIN_LOST")
                waiting.append(stage)
                return False
            _check(s.pin(trusted) and trusted == pin, "PUBLIC_PIN")
            now = h._now().value
            if proof.exists():
                at = s.read_v1(proof)["confirmed_ns"]
            else:
                _check(not link.exists(), "PUBLIC_PROOF_LOST")
                if stage == "plan":
                    public._before_capture(base, run)
                at = now
            _check(s.stamp(at) and q["received_ns"] <= at <= now, "PUBLIC_CONFIRM_CLOCK")
            marks[stage] = at
            cycle.roles._save(
                root,
                proof.name,
                dict(request=key, stage=stage, pin=trusted, confirmed_ns=at),
                worker._veto,
            )
            return True

        guard()
        slots = list(s.journal.ALL_SLOTS)
        active = dict(revision=run.sha, assignments=s.journal.assignments(slots))
        mandate = dict(
            request=key,
            copy=copy_pin,
            run=run.identity(),
            attempt=run.attempt,
            mode="LEARNING",
            slots=active,
            authority="NONE",
        )
        if not confirm("mandate", mandate):
            return None
        active_path = h._safe(queue.root, "active-slots.json")
        if not active_path.exists():
            _check(not choice_path.exists(), "PUBLIC_MANDATE_LOST")
            intake.host.immutable_json_v1(active_path, active)
        _check(owner.testnet._read(active_path) == active, "PUBLIC_MANDATE")
        if run.id not in intake.review._snapshot(queue, None):
            _check(not choice_path.exists(), "PUBLIC_JOURNAL_LOST")
            queue.enqueue(run, requested=slots)
        intake.review._snapshot(queue, run, exact_attempt=True)
        third, _ = public._mandate(base, run)
        _check(
            third and third["requested"] == slots and third["state"] in ("QUEUED", "WAIT_START"),
            "PUBLIC_ASSIGNMENT",
        )
        guard()
        plan_file, observation, question = public._paths(base, run)
        accepted = h._safe(root, "input.json")
        if accepted.exists():
            supplied = s.read_v1(accepted)
        else:
            _check(not choice_path.exists() and not pointer.exists(), "PUBLIC_INPUT_LOST")
            supplied = self.provide(base, run, key)
            guard()
            if supplied is None:
                waiting.append("generation")
                return None
        _check(
            set(supplied) == {"request", "attempt", "generation"}
            and supplied["request"] == key
            and s.stamp(supplied["attempt"])
            and supplied["attempt"] == run.attempt,
            "PUBLIC_INPUT",
        )
        original = _generation(queue, run, supplied["generation"])
        cycle.roles._save(root, accepted.name, supplied, worker._veto)
        if choice_path.exists():
            choice = s.read_v1(choice_path)
        else:
            _check(not receipt_path.exists() and not link.exists(), "PUBLIC_PLAN_LOST")
            public._before_capture(base, run)
            intake.host.immutable_json_v1(pointer, original)
            nomination = public.nominate(
                base, run, mode="LEARNING", instrument=q["instrument"], native=q["native"]
            )
            plan = public.study_plan(
                base,
                run,
                nomination,
                nomination_pin=nomination["sha256"],
                mode="LEARNING",
                comparison_pin=q["comparison"],
            )
            gen = plan["body"]["generation"]
            _check(_generation(queue, run, gen) == gen, "PUBLIC_SELECTIONS")
            research._venue(base, run, q["native"])
            choice = dict(
                mandate=s.dg(mandate),
                publication=s.dg(supplied),
                nomination=nomination,
                plan=plan,
                files=_files(source, gen),
            )
        plan = choice["plan"]
        d = s.read(plan, plan["sha256"])
        gen = d["generation"]
        scope = d["scope"]
        if "_UM_XPERP-" in q["native"]:
            appointment = s.read_v1(h._safe(worker.receiver, f"s4-calendar/{q['term']}.json"))
            design = s._read(appointment["design"], q["design"])
            products.verify(
                products.slot(q["native"]),
                design["xperp"],
                design["open_ns"],
                design["end_ns"],
                observed=research._venue(base, run, q["native"]),
            )
        scope_end = min(scope_end, int(scope["ends"] * cycle.NS))
        _check(
            choice["mandate"] == s.dg(mandate)
            and d["nomination"]
            == choice["nomination"]["sha256"]
            == s.dg(choice["nomination"]["body"])
            and d["comparison"] == q["comparison"]
            and marks["mandate"] <= choice["nomination"]["body"]["chosen_ns"] <= d["frozen_ns"]
            and (scope["instrument"], scope["native"]) == (q["instrument"], q["native"])
            and scope["run"] == run.identity()
            and scope["lane"] == "LANE_3"
            and choice["publication"] == s.dg(supplied)
            and gen == original
            and gen["selections"]["LANE_3"] == scope["selection"]
            and _files(source, gen) == choice["files"],
            "PUBLIC_CHOICE",
        )
        if not confirm("plan", choice):
            return None
        _check(d["frozen_ns"] <= marks["plan"], "PUBLIC_CONFIRM_CLOCK")
        _check(_files(source, gen) == choice["files"], "PUBLIC_CHANGED")
        if not receipt_path.exists():
            _check(not link.exists() and owner.testnet._read(pointer) == gen, "PUBLIC_ROTATION")
            if not observation.exists():
                _check(not question.exists(), "OBSERVATION_LOST")
                if h._now().value <= d["frozen_ns"]:
                    waiting.append("registration")
                    return None
                guard()
                self.observe(base, run)
                guard()
            answer = owner.before_learning(base, store, run)
            guard()
            if answer["status"] != "QUESTION_READY":
                _check(
                    answer["status"] in ("WAITING_FOR_OBSERVATION", "WAITING_FOR_KNOWLEDGE"),
                    "PUBLIC_EXPIRED",
                )
                waiting.append("observation")
                return None
            receipt = answer["receipt"]
        else:
            receipt = s.read_v1(receipt_path)["receipt"]
        bundle = public.study_roles(
            base,
            run,
            plan,
            plan_pin=plan["sha256"],
            mode="LEARNING",
            cutoff_ns=h._now().value,
            receipt_pin=receipt,
        )
        evidence = dict(
            request=key,
            plan=s.dg(choice),
            receipt=receipt,
            bundle=bundle["sha256"],
            generation=scope["generation"],
            selection=scope["selection"],
            authority="NONE",
        )
        if not confirm("receipt", evidence):
            return None
        times = bundle["body"]["shared"]["body"]
        registration = s.read_v1(owner.check_file(plan_file))["registered_ns"]
        _check(
            marks["plan"]
            <= registration
            < times["known_ns"]
            < times["cutoff_ns"]
            <= marks["receipt"],
            "PUBLIC_CONFIRM_CLOCK",
        )
        _transfer(source, target, gen, choice["files"], guard)
        guard()
        episode = cycle.JournalEpisode(base, plan, plan["sha256"], receipt, None, worker._veto)
        return signals.service.Receiver(run, episode, lambda _: None)

    def poll(self, series, *, trusted, copy_pin):
        """One pass over due inputs. Stop before any profile acknowledgement or session."""
        _check(os.environ.get("PEAK_TRADE_PAPER_ONLY") != "1", "PUBLIC_DISABLED")
        current = self.inbox.poll(series, trusted=trusted, copy_pin=copy_pin)
        paths = signals._layout(self.inbox.root)
        worker = self.inbox._worker(paths)
        bookings = {
            row["pins"]["term"]: row["pins"]
            for row in current["planning"]["days"]
            if row["status"] == "BOOKED"
        }
        outcomes = []
        for received in current["signals"]:
            if received["status"] != "WAIT_PUBLIC":
                continue
            term = received["term"]
            waiting = []

            jobs = h._safe(worker.receiver, f"receiver/s4-roles/{received['run']}")
            _check(not any(jobs.glob("confirmed-prepare-*.json")), "PUBLIC_ALREADY_ADVANCED")

            def resolve(run, packet, received=received, waiting=waiting):
                _check(
                    received["run"] == run.id and received["attempt"] == run.attempt, "PUBLIC_RUN"
                )
                return self._resolve(
                    worker, paths, received["request"], copy_pin, run, packet, waiting
                )

            readers = replace(worker.readers, episode=cycle.ScheduledPublic(resolve))
            bound = replace(worker, readers=readers, read_ack=lambda _: None)
            result = bound.resume(**bookings[term])
            _check(result["status"] in ("WAIT_PUBLIC", "WAIT_ROLES"), "PUBLIC_STEP")
            outcomes.append(
                dict(term=term, status=result["status"], pending=waiting or result.get("pending"))
            )
        return cycle._result("PUBLIC_HANDOFF", intake=current, days=outcomes)

    def drive(self, series, *, trusted, copy_pin, event):
        """Wake for custody/market evidence. Return control at the first role handoff."""
        worker = self.inbox._worker(signals._layout(self.inbox.root))
        while True:
            event.clear()
            state = self.poll(series, trusted=trusted, copy_pin=copy_pin)
            if any(row["status"] == "WAIT_ROLES" for row in state["days"]):
                return state
            wake = state["intake"]["wake_ns"]
            if wake is None and not state["days"]:
                return state
            before = h._now().value
            wake = min(wake, before + s.MIN) if wake is not None else before + s.MIN
            if wake <= before:
                continue
            _check(worker._veto() is False, "VETO")
            notified = event.wait((wake - before) / cycle.NS)
            _check(worker._veto() is False, "VETO")
            after = h._now().value
            _check(
                after > before and (notified is True or (notified is False and after >= wake)),
                "PUBLIC_WAKE",
            )
