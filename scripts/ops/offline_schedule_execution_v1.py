"""Private schedule, through four bounded sessions and their individual response packets."""

from dataclasses import dataclass, replace
import fcntl
import json
import os
from pathlib import Path

from scripts.ops import offline_schedule_public_custody_v1 as custody
from scripts.ops import offline_schedule_case_v1 as members
from src.learning import stunde_null_schedule_receiver_v1 as projection
from src.ops import independent_slot_occupancy_v1 as leases

public, signals = custody.handoff, custody.signals
s, h, cycle = custody.s, custody.h, custody.cycle
intake, roles = public.intake, cycle.roles
host = intake.host
_check = s._check


def _read(folder, name):
    return s.read_v1(intake.review._regular(h._safe(folder, name)))


def _paths(cfg):
    return {
        name: Path(cfg["n5_source"][name])
        for name in ("topology_root", "ranking_root", "universe_root")
    }


def _profile(session, slot, cfg):
    if slot == 4:
        # The existing control prepares its position in the bounded starter.
        return host.canonical_digest_v1(cfg)
    path = session / "LANE_1/slot.json" if slot == 1 else host.profile_path(session)
    return host.verify_profile(intake.review._regular(path), cfg)


@dataclass(frozen=True)
class _Round:
    receiver: object
    worker: object
    approval: host.LocalApproval

    @property
    def run(self):
        return self.worker.run

    def _guard(self, *, starting=False):
        self.receiver._guard(self.run.sha)
        self.receiver._current(self.run)
        s._guard(self.worker.source.veto)
        _check(os.environ.get("PEAK_TRADE_PAPER_ONLY") != "1", "EXECUTION_DISABLED")
        if starting:
            now = h._now().value / cycle.NS
            _check(
                self.run.created <= now < self.run.created + s.journal.RECEIVER_MAX_AGE_S,
                "EXECUTION_EXPIRED",
            )

    def _prepare(self, slot, request):
        self._guard(starting=True)
        db, root, owner, _ = self.worker._verified(slot)
        cfg = owner["config"]
        session = h._safe(db.root, self.run.session(slot))
        _check(
            request == dict(self.receiver._identity(self.run, slot, owner), config=cfg)
            and db.job(self.run, slot)["state"] == "PREPARING",
            "EXECUTION_PREPARE",
        )
        sources = _paths(cfg)
        _check(
            cfg["native_instrument_id"].upper() not in leases.active_contracts().values(),
            "EXECUTION_BUSY",
        )
        _check(host.selection(self.run, slot, sources) == cfg, "EXECUTION_SELECTION")
        claim = dict(
            request=s.dg(request), approval=host.approval_digest(self.approval, self.run, slot)
        )
        marker = h._safe(root, f"profile-request-{slot}.json")
        result = h._safe(root, f"profile-result-{slot}.json")
        if marker.exists():
            _check(_read(root, marker.name) == claim, "EXECUTION_OWNER")
        else:
            _check(
                not result.exists()
                and not any(
                    os.path.lexists(p)
                    for p in (
                        session,
                        session.with_suffix(".json"),
                        host.profile_path(session).parent,
                        session.with_name(session.name + "-inputs"),
                    )
                ),
                "EXECUTION_FOREIGN_PROFILE",
            )
            roles._save(root, marker.name, claim, self.worker.source.veto)
            with leases._file(h._safe(db.root, f"slot-{slot}.lock")) as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self._guard(starting=True)
                host.prepare(slot, session, cfg, sources, self.approval, lock)
        self._guard(starting=True)
        _check(
            cfg["native_instrument_id"].upper() not in leases.active_contracts().values(),
            "EXECUTION_BUSY",
        )
        _check(host.selection(self.run, slot, sources) == cfg, "EXECUTION_SELECTION")
        digest = _profile(session, slot, cfg)
        roles._save(root, result.name, dict(claim, profile=digest), self.worker.source.veto)

    def _binding(self, slot):
        db, root, owner, _ = self.worker._verified(slot)
        request = _read(root, f"prepare-{slot}.json")
        prepared = _read(root, f"profile-result-{slot}.json")
        cfg = owner["config"]
        body = self.receiver._identity(self.run, slot, owner)
        _check(
            request == dict(body, config=cfg)
            and prepared
            == dict(
                _read(root, f"profile-request-{slot}.json"),
                profile=_profile(db.root / self.run.session(slot), slot, cfg),
            )
            and prepared["request"] == s.dg(request)
            and prepared["approval"] == host.approval_digest(self.approval, self.run, slot),
            "EXECUTION_PROFILE",
        )
        self.receiver._confirmed(root, slot, "prepare", request)
        rows, deadline = intake.review._snapshot(db, self.run, exact_attempt=True)
        binding = intake.review._binding(
            self.receiver.receiver, self.run, slot, rows[slot], deadline, self.approval
        )
        observe = _read(root, f"observe-{slot}.json")
        _check(
            observe == dict(body, binding=s.dg(binding)) and binding["config"] == cfg,
            "EXECUTION_OBSERVE",
        )
        return binding, s.dg(observe)

    def ack(self, key):
        run = self.run
        root = h._safe(self.receiver.receiver, f"receiver/s4-roles/{run.id}")
        for slot in roles._slots:
            for stage in ("prepare", "observe"):
                path = h._safe(root, f"{stage}-{slot}.json")
                if not path.exists():
                    continue
                request = _read(root, path.name)
                if s.dg(request) != key:
                    continue
                if stage == "prepare":
                    self._prepare(slot, request)
                    return key
                if not h._safe(root, "execution.json").exists():
                    _check(not h._safe(root, f"launched-{slot}.json").exists(), "EXECUTION_LOST")
                    return None
                self._guard()
                binding, receipt = self._binding(slot)
                _check(receipt == key, "EXECUTION_RECEIPT")
                self._case(root)
                if not h._safe(root, f"launched-{slot}.json").exists():
                    return None
                launched = _read(root, f"launched-{slot}.json")
                _check(
                    launched["observe"] == key
                    and launched["case"] == s.dg(_read(root, "execution.json"))
                    and binding["dispatch_at"]
                    <= launched["at_ns"] / cycle.NS
                    <= h._now().value / cycle.NS,
                    "EXECUTION_START",
                )
                if not h._safe(root, f"entry-{slot}.json").exists():
                    return None
                _check(_read(root, f"entry-{slot}.json") == launched, "EXECUTION_ENTRY")
                # Do not read a partial manifest while the session still owns the lease.
                exited = h._safe(root, f"exited-{slot}.json")
                if exited.exists():
                    _check(_read(root, exited.name) == launched, "EXECUTION_EXIT")
                elif (
                    leases.active_contracts().get(4)
                    == binding["config"]["native_instrument_id"].upper()
                ):
                    return None
                session = h._safe(root.parents[1], run.session(slot))
                reason = "SHADOW_BUNDLE_VERIFIED" if slot in (1, 4) else "WINDOW_ENDED_OCCUPIED"
                try:
                    actual = host.read_completion(
                        slot,
                        session,
                        binding["config"],
                        run.sha,
                        binding["profile_digest"],
                        binding["dispatch_at"],
                    )
                except FileNotFoundError:
                    # An unfinished archive is never a successful acknowledgement.
                    return None
                if actual != reason:
                    return None
                self._guard()
                return key
        raise ValueError("EXECUTION_UNKNOWN_REQUEST")

    def _case(self, root):
        dispatch = _read(root, "dispatch.json")
        scope = dispatch["question"]["scope"]
        expected = dict(
            run=self.run.identity(),
            attempt=self.run.attempt,
            dispatch=s.dg(dispatch),
            native=scope["native"],
            instrument=scope["instrument"],
            selection=scope["selection"],
            tasks={str(k): s.dg(_read(root, f"observe-{k}.json")) for k in roles._slots},
            scope=host.SCOPE,
            seconds=s.journal.DURATION,
            authority="NONE",
        )
        if h._safe(root, "execution.json").exists():
            _check(_read(root, "execution.json") == expected, "EXECUTION_CHANGED")
        return expected

    def advance(self):
        run = self.run
        self._guard()
        db = s._receiver(intake)
        root = h._safe(db.root, f"s4-roles/{run.id}")
        case = self._case(root)
        bindings = {k: self._binding(k)[0] for k in roles._slots}
        issued = h._safe(root, "execution.json")
        first = not issued.exists()
        history = s.evaluation.core._day_history.get()
        if history is not None:
            history.before(self.receiver.learning, run, case, starting=first)
        if first:
            _check(
                not any(root.glob("launched-*.json")) and not any(root.glob("entered-*")),
                "EXECUTION_LOST",
            )
            self._guard(starting=True)
            with members.reservation(case["native"], s.dg(case)) as fd:
                _check(not (set(leases.active_contracts()) & {1, 2, 5}), "EXECUTION_BUSY")
                for slot, binding in bindings.items():
                    _check(db.job(run, slot)["state"] == "STARTING", "EXECUTION_STATE")
                    projection._current(binding["config"], slot, h._now().value / cycle.NS)
                pin = roles._save(root, issued.name, case, self.worker.source.veto)
                for slot, binding in bindings.items():
                    self._guard(starting=True)
                    projection._current(binding["config"], slot, h._now().value / cycle.NS)
                    note = dict(case=pin, observe=case["tasks"][str(slot)], at_ns=h._now().value)
                    roles._save(root, f"launched-{slot}.json", note, self.worker.source.veto)
                    self._guard(starting=True)
                    _spawn(root, slot, fd, pin, self.approval)
        active = first or leases.active_contracts().get(4) == case["native"].upper()
        answers = {}
        missing = []
        unresolved = []
        for slot, binding in bindings.items():
            path = h._safe(root, f"response-{slot}.json")
            launch = h._safe(root, f"launched-{slot}.json")
            if not launch.exists():
                missing.append(slot)
                _check(not path.exists(), "EXECUTION_LOST")
                continue
            note = _read(root, launch.name)
            _check(
                note["case"] == s.dg(case) and note["observe"] == case["tasks"][str(slot)],
                "EXECUTION_CHANGED",
            )
            if not path.exists():
                if db.job(run, slot)["state"] == "STARTING" and not first:
                    exit_file = h._safe(root, f"exited-{slot}.json")
                    if exit_file.exists():
                        _check(_read(root, exit_file.name) == note, "EXECUTION_EXIT")
                    if not active or exit_file.exists():
                        unresolved.append(slot)
                continue
            packet = _read(root, path.name)
            actual = self.worker.response(slot)
            _check(
                actual is not None
                and actual == packet
                and _read(root, f"entry-{slot}.json") == note,
                "EXECUTION_REPLY",
            )
            body = s.read(packet, packet["sha256"])
            row = body["row"]
            _check(
                body["task"] == binding["schedule_task"]
                and row["session"] == run.session(slot)
                and row["surface"] == s.journal.SURFACES[slot]
                and row["initial_selection"] == binding["config"]["n5_source"]["selection_digest"]
                and (row["instrument"], row["native"]) == (case["instrument"], case["native"])
                and row["status"]
                == ("O4_DUE_UNVERIFIED" if slot in (1, 4) else "CLOSED_EPISODES_FOR_REVIEW"),
                "EXECUTION_REPLY",
            )
            answers[str(slot)] = dict(
                task=body["task"], response=packet["sha256"], session=row["session"]
            )
        self._guard()
        report = dict(
            case=s.dg(case),
            answers=answers,
            unstarted=missing,
            unresolved=unresolved,
            authority="NONE",
        )
        if len(answers) == 4:
            roles._save(root, "responses.json", report, self.worker.source.veto)
        else:
            _check(not h._safe(root, "responses.json").exists(), "EXECUTION_REPLY_LOST")
        return report


def _command(session, slot, cfg, approval):
    auth = ["--operator", approval.operator, "--freigabe-identitaet", approval.approval]
    base = ["--run-root", session]
    duration = ["--duration-seconds", s.journal.DURATION]
    if slot == 1:
        return ["--folder", session, "start", "--funding-websocket", *auth]
    if slot == 4:
        sources = [arg for k, v in _paths(cfg).items() for arg in ("--" + k.replace("_", "-"), v)]
        return [
            *base,
            "--slot4-funding-websocket",
            *sources,
            *duration,
            *auth,
            "--expected-config-digest",
            host.canonical_digest_v1(cfg),
        ]
    _check(slot in (2, 5), "EXECUTION_SLOT")
    return ["start", *base, *duration]


def _spawn(root, slot, fd, pin, approval):
    # A child inherits the same contract lease. No token, service or shell is involved.
    import subprocess

    env = {
        k: v
        for k, v in os.environ.items()
        if k
        not in (
            "GH_TOKEN",
            "GITHUB_TOKEN",
            "GH_ENTERPRISE_TOKEN",
            "GITHUB_ENTERPRISE_TOKEN",
            host._PAPER_FD,
        )
    }
    return subprocess.Popen(
        [
            str(host.REPO / "scripts/pt"),
            "-B",
            "-m",
            "scripts.ops.offline_schedule_case_v1",
            str(root),
            str(slot),
            ",".join(map(str, fd)),
            pin,
            approval.operator,
            approval.approval,
        ],
        pass_fds=fd,
        cwd=host.REPO,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


@dataclass(frozen=True)
class RoleExecution:
    """Explicit, private schedule only. The bounded owner approval is supplied by the caller."""

    handoff: public.PublicHandoff
    approval: host.LocalApproval

    def _day(self, worker, paths, pins, key, copy_pin):
        stop = worker.readers.veto
        pause = self.handoff.read_pin.root / "PAUSE"
        worker = replace(
            worker,
            readers=replace(
                worker.readers, veto=lambda: stop() is not False or os.path.lexists(pause)
            ),
        )
        current = []
        waiting = []

        def resolve(run, packet):
            _check(packet["sha256"] == key, "EXECUTION_PUBLIC")
            selected = self.handoff._resolve(worker, paths, key, copy_pin, run, packet, waiting)
            if selected is None:
                return None
            source = replace(selected.source, approval=self.approval)
            selected = replace(selected, source=source)
            current.append(_Round(worker, selected, self.approval))
            return selected

        def ack(key):
            return current[-1].ack(key)

        readers = replace(worker.readers, episode=cycle.ScheduledPublic(resolve))
        bound = replace(worker, readers=readers, read_ack=ack)
        with intake.exclusive_v1(h._safe(worker.receiver, "s4-execution.lock")):
            result = bound.resume(**pins)
            if result["status"] == "WAIT_PUBLIC":
                return dict(status="WAIT_PUBLIC", pending=waiting)
            _check(result["status"] == "WAIT_ROLES" and current, "EXECUTION_PHASE")
            with s.offline_copy(worker.receiver, worker.learning):
                with intake.exclusive_v1(h._safe(worker.receiver, "s4-worker.lock")):
                    report = current[-1].advance()
        status = "RESPONSES_READY" if len(report["answers"]) == 4 else "WAIT_ROLES"
        if report["unresolved"] or report["unstarted"]:
            status = "INCOMPLETE_EXECUTION"
        return dict(
            report,
            status=status,
            wake=result.get("wake"),
            pending={
                slot: value
                for slot, value in result["pending"].items()
                if str(slot) not in report["answers"]
            },
        )

    def poll(self, series, *, trusted, copy_pin):
        _check(
            type(self.approval) is host.LocalApproval
            and self.approval.operator.strip()
            and self.approval.approval.strip()
            and os.environ.get("PEAK_TRADE_PAPER_ONLY") != "1",
            "EXECUTION_APPROVAL",
        )
        inbox = self.handoff.inbox
        _check(
            type(self.handoff.read_pin) is custody.PublicCustody
            and self.handoff.read_pin.inbox is inbox,
            "EXECUTION_CUSTODY",
        )
        state = inbox.poll(series, trusted=trusted, copy_pin=copy_pin)
        paths = signals._layout(inbox.root)
        worker = inbox._worker(paths)
        pins = {
            day["pins"]["term"]: day["pins"]
            for day in state["planning"]["days"]
            if day["status"] == "BOOKED"
        }
        days = []
        for signal in state["signals"]:
            if signal["status"] == "WAIT_PUBLIC":
                term = signal["term"]
                result = self._day(worker, paths, pins[term], signal["request"], copy_pin)
                days.append(dict(result, term=term))
        return cycle._result("ROLE_EXECUTION", intake=state, days=days)

    _finished = ("RESPONSES_READY", "ROLES_RECEIVED")

    def drive(self, series, *, trusted, copy_pin, event):
        worker = self.handoff.inbox._worker(signals._layout(self.handoff.inbox.root))
        while True:
            event.clear()
            state = self.poll(series, trusted=trusted, copy_pin=copy_pin)
            days = state["days"]
            wake = state["intake"]["wake_ns"]
            if (days and all(d["status"] in self._finished for d in days)) or (
                not days and wake is None
            ):
                return state
            # A missing sibling must not cost a completed Shadow role its O4 archive.
            if days and all(
                d["status"] in self._finished
                or (
                    d["status"] == "INCOMPLETE_EXECUTION"
                    and set(d["pending"]) <= set(d["unstarted"] + d["unresolved"])
                )
                for d in days
            ):
                return state
            now = h._now().value
            deadlines = [h._utc(d["wake"]).value for d in days if d.get("wake")]
            due = min([now + s.MIN, *deadlines, *([wake] if wake else [])])
            if due <= now:
                continue
            _check(worker._veto() is False, "VETO")
            notified = event.wait((due - now) / cycle.NS)
            after = h._now().value
            _check(
                worker._veto() is False
                and after > now
                and (notified is True or (notified is False and after >= due)),
                "EXECUTION_WAKE",
            )
