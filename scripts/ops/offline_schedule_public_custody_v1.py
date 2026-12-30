"""Automatic offline witness for the three public stages. No operator or execution rights."""

from dataclasses import dataclass
import json
import os
from pathlib import Path

from scripts.ops import offline_schedule_public_v1 as handoff

s, h, cycle = handoff.s, handoff.h, handoff.cycle
signals, public = handoff.signals, handoff.public
_check = s._check
_STAGES = ("mandate", "plan", "receipt")


def _separate(root, inbox):
    signals._layout(root)
    a, b = s._identity(root), s._identity(inbox.root)
    _check(not a.is_relative_to(b) and not b.is_relative_to(a), "CUSTODY_PATH")
    return signals._layout(inbox.root)


def _identity(root):
    st = root.stat()
    _check(root.is_dir() and st.st_uid == os.getuid() and not st.st_mode & 0o077, "CUSTODY_ROOT")
    return [str(root), st.st_dev, st.st_ino]


def _request(inbox, worker, series, key):
    receiver = worker.receiver
    # Derive the matching day from the separately held series and calendar.
    for start, terms in signals.planning._selected(series, inbox.opening):
        booking = inbox.lookup(terms["open_ns"])
        if booking is None:
            continue
        term = booking["term"]
        _check(s.pin(term), "CUSTODY_TERM")
        folder = h._safe(receiver, f"s4-calendar/{term}")
        request = h._safe(folder, "request.json")
        if not request.exists():
            continue
        q = s.read_v1(request)
        if s.dg(q) != key:
            continue
        appointment = s.read_v1(h._safe(receiver, f"s4-calendar/{term}.json"))
        booked = appointment["public_booked_ns"]
        d = cycle._validate_booking(appointment["design"], booking, booked)
        _check(
            start <= d["frozen_ns"]
            and s.dg(d) == s.dg(s._terms(d["frozen_ns"], **terms))
            and booking["baseline"] == series["baseline"]
            and all(appointment[k] == v for k, v in booking.items()),
            "CUSTODY_CALENDAR",
        )
        pins = {k: booking[k] for k in ("calendar_pin", "term", "design_pin", "baseline")}
        queue = s.journal.Journal(receiver / "receiver")
        delivery = signals._delivery(
            worker, dict(pins=pins, booked_ns=booked), request, signals._claim(queue, pins)
        )
        _check(
            delivery == s.read_v1(h._safe(folder, "delivery.json")) and delivery["request"] == key,
            "CUSTODY_DELIVERY",
        )
        identity = json.loads(q["run"])
        return q, s.journal.Run(identity[5], identity[6], identity[7], q["attempt"])
    raise ValueError("CUSTODY_REQUEST")


def _plan(base, run, q, out, mandate, candidate):
    # Re-run the selection owner before registration. Only the two historical clock
    # readings differ from a fresh calculation. Neither can be in the future.
    supplied = s.read_v1(h._safe(out, "input.json"))
    _check(supplied["request"] == s.dg(q) and supplied["attempt"] == run.attempt, "CUSTODY_INPUT")
    source = h._safe(base, f"inputs/{run.id}")
    queue = s.journal.Journal(base / "receiver")
    gen = handoff._generation(queue, run, supplied["generation"])
    new = public.nominate(
        base, run, mode="LEARNING", instrument=q["instrument"], native=q["native"]
    )
    chosen = candidate["nomination"]["body"]["chosen_ns"]
    frozen = candidate["plan"]["body"]["frozen_ns"]
    _check(
        s.stamp(chosen)
        and s.stamp(frozen)
        and q["received_ns"] <= chosen <= frozen <= new["body"]["chosen_ns"],
        "CUSTODY_CLOCK",
    )
    nomination = s.sealed(dict(new["body"], chosen_ns=chosen))
    plan = public.study_plan(
        base,
        run,
        nomination,
        nomination_pin=nomination["sha256"],
        mode="LEARNING",
        comparison_pin=q["comparison"],
    )
    _check(plan["body"]["generation"] == gen, "CUSTODY_GENERATION")
    handoff.research._venue(base, run, q["native"])
    return dict(
        mandate=s.dg(mandate),
        publication=s.dg(supplied),
        nomination=nomination,
        plan=s.sealed(dict(plan["body"], frozen_ns=frozen)),
        files=handoff._files(source, gen),
    )


def _receipt(base, run, key, choice):
    # Reconstruct the question from 07a originals, never from the proposed envelope.
    question = public._paths(base, run)[2]
    receipt = s.dg(s.read_v1(handoff.owner.check_file(question)))
    plan = choice["plan"]
    bundle = public.study_roles(
        base,
        run,
        plan,
        plan_pin=plan["sha256"],
        mode="LEARNING",
        cutoff_ns=h._now().value,
        receipt_pin=receipt,
    )
    scope = bundle["body"]["shared"]["body"]["question"]["scope"]
    return dict(
        request=key,
        plan=s.dg(choice),
        receipt=receipt,
        bundle=bundle["sha256"],
        generation=scope["generation"],
        selection=scope["selection"],
        authority="NONE",
    )


@dataclass(frozen=True)
class PublicCustody:
    """Pass as PublicHandoff.read_pin. Keep the anchor independently across restarts."""

    inbox: signals.SignalIntake
    root: Path
    anchor: str

    def _guard(self, worker):
        pause = self.root / "PAUSE"
        _check(
            worker._veto() is False
            and not (pause.exists() or pause.is_symlink())
            and os.environ.get("PEAK_TRADE_PAPER_ONLY") != "1",
            "CUSTODY_VETO",
        )

    @classmethod
    def initialize(cls, inbox, root, series, *, trusted, copy_pin, slots):
        """One autonomous policy for the whole series, before development starts."""
        paths = _separate(root, inbox)
        worker = inbox._worker(paths)
        plan = s.read(series, trusted)
        deadline = list(signals.planning._windows(plan))[0][1]["development_ns"]
        copy = s.read_v1(h._safe(inbox.root, "copy.json"))
        _check(
            s.dg(copy) == copy_pin
            and copy["series"] == trusted
            and copy == inbox._binding(worker, paths, plan, trusted, create=False),
            "CUSTODY_COPY",
        )
        _check(
            slots == list(s.journal.ALL_SLOTS) and all(type(k) is int for k in slots),
            "CUSTODY_SLOTS",
        )
        _check(
            not root.exists() and root.parent.is_dir() and h._now().value < deadline,
            "CUSTODY_START",
        )
        obj = cls(inbox, root, "")
        obj._guard(worker)
        root.mkdir(mode=0o700)
        policy = dict(
            schema="s4_public_custody.v1",
            root=_identity(root),
            copy=copy_pin,
            series=series,
            slots=slots,
            mode="LEARNING",
            authority="NONE",
        )
        with s.offline_copy(worker.receiver, worker.learning):
            worker._guard(plan["revision"])
            anchor = cycle.roles._save(root, "policy.json", policy, worker._veto)
        obj._guard(worker)
        _check(h._now().value < deadline, "CUSTODY_START")
        return cls(inbox, root, anchor)

    def __call__(self, key, stage):
        _check(s.pin(key) and stage in _STAGES and s.pin(self.anchor), "CUSTODY_STAGE")
        paths = _separate(self.root, self.inbox)
        worker = self.inbox._worker(paths)
        self._guard(worker)
        policy = s.read_v1(h._safe(self.root, "policy.json"))
        _check(
            s.dg(policy) == self.anchor
            and policy["root"] == _identity(self.root)
            and policy["authority"] == "NONE"
            and policy["mode"] == "LEARNING"
            and policy["slots"] == list(s.journal.ALL_SLOTS),
            "CUSTODY_POLICY",
        )
        copy = s.read_v1(h._safe(self.inbox.root, "copy.json"))
        _check(policy["copy"] == s.dg(copy), "CUSTODY_COPY")
        series = s.read(policy["series"], copy["series"])
        worker._guard(series["revision"])
        q, run = _request(self.inbox, worker, series, key)
        base = paths[2]
        out = h._safe(base, f"s4-public/{key}")
        vault = h._safe(self.root, key)
        with handoff.intake.exclusive_v1(h._safe(self.root, "witness.lock")):
            previous = {}
            for name in _STAGES:
                path = h._safe(vault, name + ".json")
                candidate = s.read_v1(h._safe(out, name + ".json"))
                if path.exists():
                    proof = s.read_v1(path)
                    _check(
                        proof == dict(anchor=self.anchor, request=key, stage=name, body=candidate)
                        and s.dg(proof["body"]) == s.dg(candidate),
                        "CUSTODY_CHANGED",
                    )
                    expected = proof["body"]
                else:
                    _check(
                        name == stage
                        and not h._safe(out, name + "-confirmed.json").exists()
                        and not any(
                            h._safe(vault, later + ".json").exists()
                            for later in _STAGES[_STAGES.index(name) + 1 :]
                        ),
                        "CUSTODY_LOST",
                    )
                    if stage == "mandate":
                        public._before_capture(base, run)
                        expected = dict(
                            request=key,
                            copy=policy["copy"],
                            run=run.identity(),
                            attempt=run.attempt,
                            mode="LEARNING",
                            slots=dict(
                                revision=run.sha, assignments=s.journal.assignments(policy["slots"])
                            ),
                            authority="NONE",
                        )
                    elif stage == "plan":
                        expected = _plan(base, run, q, out, previous["mandate"], candidate)
                    else:
                        expected = _receipt(base, run, key, previous["plan"])
                    _check(s.dg(candidate) == s.dg(expected), "CUSTODY_MISMATCH")
                    self._guard(worker)
                    worker._guard(run.sha)
                    cycle.roles._save(
                        vault,
                        path.name,
                        dict(anchor=self.anchor, request=key, stage=name, body=expected),
                        worker._veto,
                    )
                previous[name] = expected
                if name == stage:
                    self._guard(worker)
                    return s.dg(expected)
        raise ValueError("CUSTODY_STAGE")
