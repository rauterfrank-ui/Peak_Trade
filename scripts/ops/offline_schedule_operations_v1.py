"""Event-driven, offline commissioning up to 12a. No timer, signer or launch rights."""

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Callable

from scripts.ops import offline_schedule_admission_v1 as admission
from scripts.ops import offline_schedule_evidence_v1 as evidence
from scripts.ops import offline_schedule_progress_host_v1 as mac
from scripts.ops import offline_schedule_rehearsal_v1 as drill
from src.learning import stunde_null_schedule_roles_v1 as roles

s, duty, check, inputs = evidence.s, evidence.duty, evidence.check, evidence.inputs
VERSION = "s4.schedule.operations.v1"


@dataclass(frozen=True)
class Custody:
    """Independent pins, already provisioned transport and client signing boundary."""

    origin: dict
    trusted: str
    grant: dict | None = None
    grant_pin: str | None = None
    sign: Callable | mac.ClientApproval | None = None
    exchange: Callable | None = None

    def open(self, directory, veto):
        policy = s.read(self.origin, self.trusted)
        grant = mac._policy(self.grant, self.grant_pin)
        admission.bound(grant)
        check(
            grant["binding"] == mac.proof.scope(policy["cycle"], self.trusted, policy["progress"])
            and type(directory) is drill.auth.Directory
            and directory.cycle == policy["cycle"]
            and directory.generation == grant["generation"]
            and s.stamp(directory.generation)
            and directory.public not in (grant["client"], grant["reader"], policy["progress"]),
            "OPERATIONS_BINDING",
        )
        progress = mac.client(
            s.sealed(grant),
            trusted=self.grant_pin,
            sign=self.sign,
            exchange=self.exchange,
            veto=veto,
        )
        archive = evidence.custody(
            trusted=self.trusted, origin=s.sealed(policy), veto=veto, progress=progress
        )
        return archive, grant


def _roster(order):
    # Alternatives are not assignments. A later day may be the first confirmed capture.
    return {
        name: duty.ready.products.slot(name).instrument_id
        for item in order["entries"]
        for name in item["universe"]
    }


def _mapping():
    check(
        roles._slots == (1, 4, 2, 5)
        and set(s.journal.SURFACES) == set(roles._slots)
        and set(s.journal.ROLES) == {*roles._slots, 3},
        "OPERATIONS_ROLES",
    )
    return dict(
        selection="FIRST_SLOT_3",
        comparisons=[[1, 4], [2, 5]],
        private=list(roles._slots),
        exits=sorted(s.journal.ROLES),
        schedule=dict(mode="schedule", manual_id=None),
        exercise=dict(mode="manual", authority="NONE"),
    )


def _prepare(owner, grant, directory, targets, expected):
    order, _ = owner._request()
    check(order["revision"] == grant["revision"], "OPERATIONS_REVISION")
    case = owner.archive._load("commission/mandate")["body"]["case"]
    end = drill.calendar_end(grant, case)
    check(duty.now() < end, "OPERATIONS_EXPIRED")
    admission.match(order, grant, evidence.q.ctx._at)
    roster = _roster(order)
    request = dict(
        schema=VERSION,
        cycle=owner.archive.cycle,
        generation=directory.generation,
        revision=order["revision"],
        custody=owner.archive.trusted,
        grant=owner.archive.progress.reservation["grant"],
        directory=directory.public,
        request=owner.trusted,
        mandate=owner.mandate.trusted,
        roster=roster,
        mapping=_mapping(),
        authority="NONE",
    )
    if expected is None:
        check(targets is None, "OPERATIONS_UNTRUSTED")
        return s.sealed(dict(request, status="AWAITING_12A", missing=["independent_targets"]))
    check(s.pin(expected) and targets is not None, "OPERATIONS_TARGETS")
    index = s.read(targets, expected)
    check(set(index) == set(roster), "OPERATIONS_ROSTER")
    plans = {}
    common = None
    generations = set()
    for native, target in index.items():
        plan = drill.prepare(owner, target, trusted=target["sha256"], directory=directory)
        body = drill._scope(plan, plan["sha256"])
        limits = body["target"]
        shared = {k: v for k, v in limits.items() if k not in ("reachability", "generation_pin")}
        if common is None:
            common = shared
        check(
            shared == common
            and limits["generation_pin"] not in generations
            and limits["calendar_end_ns"] == end
            and limits["auditor"]
            not in (grant["client"], grant["reader"], grant["binding"]["public"])
            and body["selection"] == request["mapping"]["selection"]
            and all(pair["shared_minutes"] == 720 for pair in body["pairs"]),
            "OPERATIONS_SCOPE",
        )
        generations.add(limits["generation_pin"])
        plans[native] = plan
    owner._guard()
    deadline = order["plan"]["body"]["start_ns"] - common["start_reserve_ns"]
    check(duty.now() <= deadline, "DRILL_TIMING")
    return s.sealed(
        dict(request, status="PLAN_ONLY", targets=expected, plans=plans, receive_by_ns=deadline)
    )


@dataclass(frozen=True)
class Operations:
    """One wake-up from the external custodian. Reconstruct every step on redelivery."""

    veto: Callable
    custody: Custody | None = None
    directory: drill.auth.Directory | None = None
    originals: inputs.Inbox | None = None
    destination: inputs.Inbox | None = None
    signatures: inputs.Inbox | None = None
    current: Callable | None = None

    def _stop(self):
        return self.veto() is not False or (
            self.directory is not None and self.directory.veto() is not False
        )

    def _guard(self):
        check(not self._stop(), "OPERATIONS_VETO")

    def _event(self, targets, expected, history, *, receive=False):
        duty.h.attribution._offline()
        self._guard()
        if self.custody is None:
            return evidence.custody(trusted=None, origin=None, veto=self._stop), None
        check(type(self.custody) is Custody, "OPERATIONS_CUSTODY")
        if self.custody.grant is None:
            check(self.custody.grant_pin is None, "OPERATIONS_GRANT_LOST")
            return evidence.custody(
                trusted=self.custody.trusted, origin=self.custody.origin, veto=self._stop
            ), None
        missing = [
            k
            for k in ("directory", "originals", "destination", "signatures", "current")
            if getattr(self, k) is None
        ]
        missing.extend(
            k for k in ("grant_pin", "sign", "exchange") if getattr(self.custody, k) is None
        )
        if missing:
            return inputs._pending("AWAITING_PROVIDERS", missing), None
        archive, grant = self.custody.open(self.directory, self._stop)
        check(archive.lookup("commission/request") is None, "OPERATIONS_ALREADY_ADVANCED")

        if receive:
            check(archive.lookup("commission/mandate") is not None, "OPERATIONS_UNCONFIRMED")

        checked = set()

        def registered(cycle, generation):
            reference = self.current(cycle, generation)
            self._guard()
            if reference is not None and reference not in checked:
                packet = self.originals(reference)
                if packet is not None:
                    row = s.read(packet, reference)
                    check(row["revision"] == grant["revision"], "OPERATIONS_REVISION")
                    drill.calendar_end(grant, row)
                    checked.add(reference)
            return reference

        owner = evidence.supply(
            archive,
            directory=self.directory,
            originals=self.originals,
            destination=self.destination,
            signatures=self.signatures,
            current=registered,
            veto=self._stop,
            history=history,
        )
        self._guard()
        if type(owner) is not inputs.api.Commission:
            return owner, None
        result = _prepare(owner, grant, self.directory, targets, expected)
        self._guard()
        check(archive.lookup("commission/request") is None, "OPERATIONS_ALREADY_ADVANCED")
        return result, owner

    def archive_event(self, connection):
        """Post-12a only. An already registered programme or an independent recovery order."""
        from scripts.ops import offline_schedule_archive_keys_v1 as escrow

        duty.h.attribution._offline()
        self._guard()
        check(type(connection) is escrow.Connection, "OPERATIONS_ARCHIVE")
        return connection.handle(self)

    def _calendar_review(self, request):
        """Project untrusted inputs before issuance. No registration or approval."""
        duty.h.attribution._offline()
        self._guard()
        check(
            self.custody is None
            and type(request) is dict
            and set(request) == {"calendar", "candidates", "terms"},
            "OPERATIONS_CALENDAR_REQUEST",
        )
        source = s.dg(request)
        # Keep the draft independent of subsequent edits to the supplied dictionaries.
        snapshot = s.read(dict(body=request, sha256=source), source)
        terms = snapshot["terms"]
        check(
            type(terms) is dict
            and set(terms)
            == {
                "cycle",
                "generation",
                "revision",
                "known_ns",
                "start_ns",
                "occupied",
                "limits",
                "ceiling",
                "reserve",
                "volumes",
            }
            and type(terms["revision"]) is str
            and len(terms["revision"]) == 40
            and all(c in "0123456789abcdef" for c in terms["revision"]),
            "OPERATIONS_CALENDAR_TERMS",
        )
        providers = evidence.providers
        try:
            roster = providers.candidates(snapshot["candidates"])
            calendar = providers.prebind(
                schedule=snapshot["calendar"],
                eligible={day: row["universe"] for day, row in roster.items()},
                **terms,
            )
        except (KeyError, TypeError, IndexError, AttributeError) as exc:
            raise ValueError("S4_SCHEDULE_OPERATIONS_CALENDAR_INPUT") from exc
        body = calendar["body"]
        self._guard()
        check(source == s.dg(request), "OPERATIONS_CALENDAR_CHANGED")
        check(
            body["known_ns"] <= duty.now() < body["start_ns"] - body["limits"]["start_reserve_ns"],
            "OPERATIONS_CALENDAR_TIME",
        )
        return s.sealed(
            dict(
                schema=VERSION,
                status="AWAITING_INDEPENDENT_CALENDAR",
                authority="NONE",
                source=source,
                calendar=calendar,
            )
        )

    def poll(self, *, targets=None, expected=None, history=None, calendar_request=None):
        """Return a prior calendar for review, a pending offer or a plan, never approval."""
        if calendar_request is not None:
            check(
                targets is None and expected is None and history is None,
                "OPERATIONS_CALENDAR_REQUEST",
            )
            return self._calendar_review(calendar_request)
        result, _ = self._event(targets, expected, history)
        self._guard()
        return result

    def read_calendar_review(self, packet, *, request, source_pin):
        """Rebuild from separately pinned inputs. Return only the unapproved offer."""
        expected = self._calendar_review(request)
        check(
            s.pin(source_pin)
            and expected["body"]["source"] == source_pin
            and type(packet) is dict
            and set(packet) == {"body", "sha256"},
            "OPERATIONS_CALENDAR_SOURCE",
        )
        result = s.read(packet, expected["sha256"])
        self._guard()
        return result

    def preflight_cycle(self, **sources):
        """Measure, collect public inputs, check and restore without an operating grant."""
        from scripts.ops import offline_schedule_preflight_v1 as pre

        self._guard()
        check(self.custody is None and self.directory is None, "PRE_SCOPE")
        result = pre.cycle(self, **sources)
        self._guard()
        return result

    def preflight(self, **sources):
        """One explicit, read-only preflight. It has no grant or custody interface."""
        from scripts.ops import offline_schedule_preflight_v1 as pre

        self._guard()
        check(self.custody is None and self.directory is None, "PRE_SCOPE")
        result = pre.compare(self, **sources)
        self._guard()
        return result

    def inspect_dormant_calendar(self, *, request, frozen, reference, start_ns, known_ns, occupied):
        """Run the system comparison in an isolated child. No custody or approval input."""
        import os
        import subprocess

        self._guard()
        check(
            self.custody is None and type(frozen) is bytes and s.pin(reference), "INSPECTION_SCOPE"
        )
        packet = self.poll(calendar_request=request)
        source = s.dg(request)
        self.read_calendar_review(packet, request=request, source_pin=source)
        message = dict(
            offer=packet,
            source=source,
            request=request,
            frozen=frozen.decode("utf-8"),
            reference=reference,
            start_ns=start_ns,
            known_ns=known_ns,
            occupied=occupied,
        )
        payload = json.dumps(
            message, allow_nan=False, separators=(",", ":"), ensure_ascii=False
        ).encode()
        check(len(payload) <= 40 * 2**20, "INSPECTION_SIZE")
        root = Path(__file__).resolve().parents[2]
        self._guard()
        result = subprocess.run(
            [
                str(root / "scripts/pt"),
                "-I",
                "-S",
                "-B",
                "scripts/ops/offline_schedule_calendar_inspector_v1.py",
            ],
            cwd=root,
            input=payload,
            capture_output=True,
            timeout=60,
            check=False,
            env=dict(
                PATH="/usr/bin:/bin:/usr/sbin:/sbin",
                HOME=os.path.expanduser("~"),
                PYTHONDONTWRITEBYTECODE="1",
                UV_OFFLINE="1",
            ),
        )
        self._guard()
        check(result.returncode == 0 and s.dg(request) == source, "INSPECTION_REJECTED")
        comparison = json.loads(result.stdout)
        check(
            type(comparison) is dict
            and comparison.get("schema") == "s4.schedule.calendar.inspection.v1"
            and comparison.get("authority") == "NONE"
            and comparison.get("status") == "BLOCKED"
            and comparison.get("revision") == request["terms"]["revision"]
            and comparison.get("model_consistent") is True
            and comparison.get("missing")
            and "calendar_pin" not in comparison,
            "INSPECTION_RESULT",
        )
        return comparison

    def receive(self, packet, *, trusted, targets, expected, history=None):
        """12a side: external readback of the frozen plan before any acquisition."""
        body = s.read(packet, trusted)
        check(
            s.pin(trusted)
            and body["status"] == "PLAN_ONLY"
            and body["authority"] == "NONE"
            and body["targets"] == expected,
            "OPERATIONS_HANDOVER",
        )
        result, owner = self._event(targets, expected, history, receive=True)
        check(owner is not None and result["sha256"] == trusted, "OPERATIONS_CHANGED")
        self._guard()
        check(duty.now() <= body["receive_by_ns"], "DRILL_TIMING")
        return owner

    def advance(self, *, lookup, inbox, history=None):
        """One external event, no self-ack. lookup sees only cycle, generation and request."""
        pending, owner = self._event(None, None, history)
        if owner is None:
            self._guard()
            return pending
        check(type(inbox) is inputs.Inbox, "OPERATIONS_INBOX")
        for root in (
            owner.archive.root,
            owner.archive.witness,
            self.originals.root,
            self.destination.root,
            self.signatures.root,
        ):
            inputs.api.custody.files._separate(inbox.root, root)
        body = pending["body"]
        key = (body["cycle"], body["generation"], body["request"])
        state = lookup(*key)
        self._guard()
        if state is None:
            return pending
        target_pin, accepted = state
        check(s.pin(target_pin) and (accepted is None or s.pin(accepted)), "OPERATIONS_PIN")
        targets = inbox(target_pin)
        check(targets is not None, "OPERATIONS_TARGET_LOST")
        if accepted is None:
            grant = mac._policy(self.custody.grant, self.custody.grant_pin)
            packet = _prepare(owner, grant, self.directory, targets, target_pin)
            result = s.sealed(
                dict(status="AWAITING_12A_READBACK", authority="NONE", proposal=packet)
            )
        else:
            packet = inbox(accepted)
            check(packet is not None, "OPERATIONS_PLAN_LOST")
            result = self.receive(
                packet, trusted=accepted, targets=targets, expected=target_pin, history=history
            )
        check(lookup(*key) == (target_pin, accepted), "OPERATIONS_CHANGED")
        check(
            inbox(target_pin) == targets and (accepted is None or inbox(accepted) == packet),
            "OPERATIONS_CHANGED",
        )
        owner._guard()
        check(owner.archive.lookup("commission/request") is None, "OPERATIONS_ALREADY_ADVANCED")
        check(duty.now() <= packet["body"]["receive_by_ns"], "DRILL_TIMING")
        self._guard()
        return result


def _appointments(host, scope, native, instrument):
    """Cold read only. The first confirmed publication owns every subsequent day."""
    bound = []
    days = host._plan()["days"]
    check(len(days) == len(scope["days"]), "OPERATIONS_DAYS")
    for entry, day in zip(days, scope["days"], strict=True):
        preview = entry["preview"]
        p = preview["body"]
        check(
            p["open_ns"] == day["open_ns"]
            and p["revision"] == scope["revision"]
            and p["due_ns"] == day["due_ns"],
            "OPERATIONS_DAY",
        )
        key = str(p["open_ns"])
        pin = host._get(key + "/manifest")
        if pin is None:
            if host._get(key + "/claim") is not None:
                return None
            continue
        check(host._get(key + "/claim") == preview["sha256"], "OPERATIONS_CLAIM")
        root = Path(p["root"])
        stop = duty.supply._stop(root, host.veto)
        manifest, _ = duty.ready._open(root, preview, preview["sha256"], pin, stop)
        seed = manifest["first"][key]
        choice = seed["choice"]
        check(
            choice["lane"] == "LANE_3"
            and choice["authority"] == "NONE"
            and choice["revision"] == scope["revision"]
            and choice["native"] == native
            and choice["instrument"] == instrument,
            "OPERATIONS_FIRST_CHOICE",
        )
        original = duty.supply._Calendar(
            root / "source", manifest["series"], manifest["first"], stop
        )
        booking = original.lookup(p["open_ns"])
        if booking is None:
            check(duty.now() < p["development_ns"], "OPERATIONS_BOOKING_LOST")
            return None
        cal = s.read(booking["calendar"], booking["calendar_pin"])
        (term,) = cal["terms"]
        check(
            term["mode"] == "schedule"
            and term["manual_id"] is None
            and term["due"] * duty.NS == day["due_ns"]
            and term["revision"] == p["revision"]
            and term["id"] == booking["term"]
            and stop() is False,
            "OPERATIONS_CALENDAR",
        )
        bound.append(
            dict(
                open_ns=p["open_ns"],
                manifest=pin,
                choice=s.dg(seed),
                term=term["id"],
                calendar=booking["calendar_pin"],
                known_ns=seed["known_ns"],
            )
        )
    return bound or None


def _exercise(snapshot, scope, roster):
    """Reconcile a separately pinned supervision receipt. Never infer an exit from a reply."""
    target = scope["target"]
    native = snapshot["native"]
    check(
        snapshot["schema"] == drill.supervision.VERSION
        and snapshot["authority"] == "NONE"
        and snapshot["generation"] == target["generation_pin"]
        and snapshot["parents"]["generation"] == snapshot["generation"]
        and snapshot["instrument"] == roster[native]
        and s.pin(snapshot["case"])
        and s.pin(snapshot["contract"])
        and all(
            snapshot[k] is False
            for k in (
                "resend_authorized",
                "automatic_followup",
                "training_allowed",
                "productive_apply_authorized",
            )
        ),
        "OPERATIONS_EXERCISE",
    )
    values = json.loads(snapshot["run"])
    check(type(values) is list and len(values) == 8 and s.stamp(values[5]), "OPERATIONS_MANUAL")
    run = s.journal.Run(values[5], values[6], values[7], 1)
    check(
        run.manual
        and run.sha == scope["revision"]
        and run.identity() == snapshot["run"]
        and s.stamp(run.created)
        and s.stamp(snapshot["as_of"])
        and target["ready_ns"]
        <= run.created * duty.NS
        <= snapshot["as_of"] * duty.NS
        <= min(duty.now(), target["shutdown_ns"]),
        "OPERATIONS_MANUAL",
    )
    paths = snapshot["paths"]
    check(
        len(paths) == 5
        and sorted(r["slot"] for r in paths) == scope["slots"]
        and all(
            type(r["slot"]) is int
            and r["session"] == run.session(r["slot"])
            and (r["surface"], r["role"]) == drill.supervision.roles.public._ROLES[r["slot"]]
            and (r["slot"] != 3 or r["status"] == "TOPOLOGY_ONLY")
            for r in paths
        ),
        "OPERATIONS_SESSIONS",
    )
    return run


def review(packet, *, trusted, intake, programme, snapshot, snapshot_pin):
    """Subsequent 12a readback only. No acquisition, registration or stop operation."""
    duty.h.attribution._offline()
    body = s.read(packet, trusted)
    seen = drill.supervision.read(snapshot, snapshot_pin)
    native = seen["native"]
    check(
        s.pin(trusted)
        and s.pin(snapshot_pin)
        and body["schema"] == VERSION
        and body["authority"] == "NONE"
        and body["status"] == "PLAN_ONLY"
        and body["mapping"] == _mapping()
        and native in body["plans"],
        "OPERATIONS_PLAN",
    )
    plan = body["plans"][native]
    pin = plan["sha256"]
    scope = drill._scope(plan, pin)
    run = _exercise(seen, scope, body["roster"])
    host = drill.reopen(intake, plan, trusted=pin, programme=programme)
    check(
        intake.archive.trusted == body["custody"]
        and scope["revision"] == body["revision"]
        and scope["target"]["generation"] == body["generation"]
        and scope["target"]["cycle"] == body["cycle"]
        and scope["target"]["request"] == body["request"]
        and scope["mandate"] == body["mandate"]
        and intake.archive.progress.reservation is not None
        and intake.archive.progress.reservation["grant"] == body["grant"]
        and host.veto() is False,
        "OPERATIONS_CUSTODY",
    )
    appointments = _appointments(host, scope, native, seen["instrument"])
    check(host.veto() is False, "OPERATIONS_VETO")
    if appointments is None:
        return inputs._pending("AWAITING_SCHEDULE", ["confirmed_slot_3_booking"])
    check(appointments[0]["known_ns"] <= run.created * duty.NS, "OPERATIONS_EARLY")
    if seen["observations_complete"] is not True:
        return inputs._pending(
            "AWAITING_EXERCISE",
            [
                row["session"]
                for row in seen["paths"]
                if row["slot"] != 3 and row["status"] != "OBSERVED"
            ],
        )
    check(
        all(row["status"] == "OBSERVED" for row in seen["paths"] if row["slot"] != 3),
        "OPERATIONS_OBSERVATIONS",
    )
    return s.sealed(
        dict(
            schema=VERSION,
            status="REVIEW_ONLY",
            authority="NONE",
            handover=trusted,
            programme=programme,
            plan=pin,
            snapshot=snapshot_pin,
            generation=seen["generation"],
            native=native,
            instrument=seen["instrument"],
            first=appointments[0]["choice"],
            appointments=appointments,
            case=seen["case"],
            paths=seen["paths"],
            manual_id=run.id,
            load_confirmed=False,
            stop_confirmed=False,
            learning_effect_confirmed=False,
        )
    )
