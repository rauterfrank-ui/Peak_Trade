"""Plan and inspect an isolated S4 12a rehearsal. Never install, start or release a budget."""

from pathlib import Path

from scripts.ops import offline_schedule_admission_v1 as admission
from scripts.ops import offline_schedule_inputs_v1 as inputs
from scripts.ops import offline_schedule_progress_host_v1 as mac
from scripts.ops import offline_schedule_confirmations_v1 as auth
from scripts.ops.paper_evidence_v1 import handover
from src.learning import stunde_null_supervision_v1 as supervision

s, duty, check, q = inputs.s, inputs.duty, inputs.check, inputs.q
VERSION = "s4.schedule.rehearsal.v1"
STAGES = ("measurement", "booking", "training", "confirmation")
FAULTS = {
    "missing_folder": "HOLD",
    "empty_closure": "HOLD",
    "lost_heartbeat": "BLOCK_STARTS",
    "examiner_down": "MANUAL_REVIEW",
    "late_archive": "MANUAL_REVIEW",
    "uncertain_delivery": "RECONCILE_ONLY",
    "lost_ack": "REDELIVER_SAME_ID",
    "recipient_down": "WAIT_RECEIVER",
    "veto": "BLOCK_STARTS",
    "still_running": "STOP_UNCONFIRMED",
}
CUTS = {f"{stage}/{side}": stage for stage in STAGES for side in ("before", "after")}


def calendar_end(grant, case):
    """The host tail belongs to the grant, never to the work interval."""
    end = grant["until_ns"] - grant["timeout_ns"]
    check(
        s.stamp(case["known_ns"])
        and s.stamp(case["until_ns"])
        and grant["known_ns"] <= case["known_ns"] < end < case["until_ns"] <= grant["until_ns"],
        "DRILL_GRANT_INTERVAL",
    )
    return end


def _calendar(owner, order, case, limits):
    progress = owner.archive.progress
    claim = progress.reservation
    if claim is None:
        # Standalone offline rehearsal without a Mac host.
        check(progress.grant is None, "DRILL_GRANT")
        return
    check(progress.grant is not None, "DRILL_GRANT")
    grant = mac._policy(progress.grant, claim["grant"])
    end = calendar_end(grant, case)
    check(
        mac.reservation(progress.grant, claim["grant"]) == claim
        and grant["binding"]
        == mac.proof.scope(case["cycle"], owner.archive.trusted, progress.public)
        and grant["revision"] == case["revision"]
        and grant["generation"] == case["generation"]
        and grant["timeout_ns"] == progress.timeout_ns
        and s.stamp(limits["calendar_end_ns"])
        and limits["calendar_end_ns"] == end
        and duty.now() < end,
        "DRILL_GRANT",
    )
    admission.match(order, grant, q.ctx._at, limits)


def external_locations(plan, identity):
    """Project the fixed custody roles for independent comparison before signing."""
    root = Path(identity[0])
    check(duty.storage._identity(str(root)) == identity and root.parent != root, "DRILL_ROOT")
    ticket = plan["storage"]
    body = s.read(ticket, ticket["sha256"])
    profile = body["profile"]
    paths = body["locations"]
    fixed = {"budget": profile["budget"]}
    for role in ("primary", "witness"):
        fixed[role] = profile["custody"][role]
    marker = plan.get("handoff")
    retained = {}
    if marker is not None:
        retained["handoff"] = marker["location"]
        if "custody" in marker:
            custody = marker["custody"]
            retained["failure_custody"] = custody["root"]
            if "checkpoints" in custody:
                retained["checkpoints"] = custody["checkpoints"]
    fixed.update({role: item[0] for role, item in retained.items()})
    check(len(set(fixed.values())) == len(fixed), "DRILL_LOCATIONS")
    external = {}
    isolated = [root]
    for role, name in fixed.items():
        check(name in paths and paths[name][0] is False, "DRILL_LOCATIONS")
        actual = duty.storage._identity(name)
        check(actual == paths[name][1] == retained.get(role, actual), "DRILL_IDENTITY")
        folder = Path(name)
        if not folder.is_relative_to(root):
            external[role] = actual
            isolated.append(folder)
    outside = {item[0] for item in external.values()}
    check(
        all(
            name in outside or (Path(name) != root and Path(name).is_relative_to(root))
            for name in paths
        ),
        "DRILL_ISOLATION",
    )
    for i, folder in enumerate(isolated):
        for other in (Path.cwd(), Path(__file__).resolve().parents[2], *isolated[:i]):
            a, b = s._identity(folder), s._identity(other)
            check(not a.is_relative_to(b) and not b.is_relative_to(a), "DRILL_ISOLATION")
    return external


def _locations(plan, limits):
    expected = external_locations(plan, limits["root"])
    check(s.dg(limits.get("external", {})) == s.dg(expected), "DRILL_EXTERNAL")


def prepare(owner, target, *, trusted, directory):
    """External scope before first acquisition. Retain the output pin outside the target."""
    order, _ = owner._request()
    q._release(order["revision"], order["release"])
    owner._guard()
    limits = s.read(target, trusted)
    case = owner.archive._load("commission/mandate")["body"]["case"]
    check(
        type(directory) is auth.Directory and directory.public == limits["directory"],
        "DRILL_DIRECTORY",
    )
    directory.independent(case)
    check(
        directory.state(case["cycle"]) == dict(index=case["origin"], case=s.dg(case)),
        "DRILL_DIRECTORY",
    )
    ticket = order["plan"]["body"]["storage"]
    grid = order["calendar"]
    check(
        set(limits) - {"external"}
        == {
            "cycle",
            "generation",
            "generation_pin",
            "request",
            "root",
            "auditor",
            "directory",
            "ready_ns",
            "start_reserve_ns",
            "shutdown_ns",
            "stop_reserve_ns",
            "archive_reserve_ns",
            "calendar_end_ns",
            "reachability",
            "authority",
        }
        and limits["authority"] == "NONE"
        and limits["request"] == owner.trusted
        and s.pin(limits["generation_pin"])
        and s.stamp(limits["generation"])
        and limits["generation"] == case["generation"]
        and limits["cycle"] == case["cycle"]
        and len(grid["pairs"]) == len(grid["days"]) - 1
        and all(row["original"] for row in grid["days"]),
        "DRILL_SCOPE",
    )
    _calendar(owner, order, case, limits)
    _locations(order["plan"]["body"], limits)
    for role in ("auditor", "directory"):
        key = limits[role]
        check(
            s.pin(key)
            and q.trace.crypto_core_ed25519_is_valid_point(bytes.fromhex(key))
            and all(key not in keys for keys in case["keys"].values()),
            "DRILL_INDEPENDENCE",
        )
    check(limits["auditor"] != limits["directory"], "DRILL_INDEPENDENCE")
    start = order["plan"]["body"]["start_ns"]
    last = max(
        max(row["observation_end_ns"] + s.MIN, row["second_close_ns"] + 360 * s.MIN)
        for row in grid["days"]
    )
    check(
        all(s.stamp(v) for k, v in limits.items() if k.endswith("_ns"))
        and case["known_ns"] <= limits["ready_ns"] <= duty.now()
        and duty.now() + limits["start_reserve_ns"] <= start < case["inputs_until_ns"]
        and last < limits["shutdown_ns"]
        and limits["shutdown_ns"] + limits["stop_reserve_ns"] + limits["archive_reserve_ns"]
        <= limits["calendar_end_ns"]
        < case["until_ns"],
        "DRILL_TIMING",
    )
    # Reachability is a separate, signed response from each endpoint.
    reach = limits["reachability"]
    challenge = {k: v for k, v in limits.items() if k != "reachability"}
    check(set(reach) == set(case["keys"]), "DRILL_ENDPOINT")
    for role, keys in case["keys"].items():
        check(sorted(reach[role]) == keys, "DRILL_ENDPOINT")
        for key in keys:
            q.trace._verify(
                key,
                challenge,
                VERSION,
                role,
                key,
                reach[role][key],
                case["known_ns"],
                limits["ready_ns"],
            )
    days = []
    for row in grid["days"]:
        due, shadow, floor = q.ready.funding.role_floor(row["open_ns"])
        item = order["entries"][len(days)]
        check(
            row["observation_start_ns"] - s.MIN - item["draft"]["journal"]["lead_ns"] > floor,
            "DRILL_ROLE_CONFLICT",
        )
        days.append(
            dict(
                open_ns=row["open_ns"],
                due_ns=due,
                earliest_shadow_ns=shadow,
                earliest_role_end_ns=floor,
                first_close_ns=row["first_close_ns"],
                second_close_ns=row["second_close_ns"],
            )
        )
    check(
        duty.watch.intake._MAX_END_AGE_SECONDS == 600 and s.journal.RECEIVER_MAX_AGE_S == 3600,
        "DRILL_CLOCK",
    )
    duty.storage._access(ticket, preview=True)
    owner._guard()
    _locations(order["plan"]["body"], limits)
    _calendar(owner, order, case, limits)
    check(duty.now() + limits["start_reserve_ns"] <= start, "DRILL_TIMING")
    return s.sealed(
        dict(
            schema=VERSION,
            status="PLAN_ONLY",
            authority="NONE",
            target=limits,
            scope=trusted,
            revision=order["revision"],
            mandate=owner.mandate.trusted,
            ticket=ticket["sha256"],
            archive_seconds=600,
            receiver_seconds=3600,
            days=days,
            pairs=grid["pairs"],
            scenarios=[*FAULTS, *CUTS],
            selection="FIRST_SLOT_3",
            slots=sorted(s.journal.ROLES),
        )
    )


def reopen(intake, plan, *, trusted, programme):
    """Reconstruct only an already registered programme. Never retry a registration."""
    scope = _scope(plan, trusted)
    check(
        type(intake) is inputs.Intake and intake.archive.lookup("commission/mandate") is not None,
        "DRILL_UNCONFIRMED",
    )
    owner = intake.poll()
    check(
        type(owner) is inputs.api.Commission
        and owner.trusted == scope["target"]["request"]
        and owner.mandate.trusted == scope["mandate"],
        "DRILL_REOPEN",
    )
    order, profile = owner._request()
    archive = owner.archive
    case = archive._load("commission/mandate")["body"]["case"]
    _calendar(owner, order, case, scope["target"])
    _locations(order["plan"]["body"], scope["target"])
    check(
        s.pin(programme)
        and order["revision"] == scope["revision"]
        and order["calendar"]["pairs"] == scope["pairs"]
        and owner.archive.cycle == scope["target"]["cycle"]
        and archive.lookup("commission/request") == owner.trusted
        and archive.lookup("commission/registered") == programme
        and archive.lookup("commission/programme") == programme == archive.lookup("programme")
        and order["plan"]["body"]["storage"]["sha256"] == scope["ticket"],
        "DRILL_REGISTERED",
    )
    packet = archive.original(programme)
    owner._assignment(packet, order)
    keeper = inputs.api.custody.Journal(archive, programme)
    host = duty.Programme(
        Path(profile["office"]), Path(profile["vault"]), programme, owner._stop, keeper
    )
    body = host._plan()
    check(
        s.dg(body) == programme and duty.storage.check_programme(body)["sha256"] == scope["ticket"],
        "DRILL_PROGRAMME",
    )
    duty.dispatch.verify(host.office, programme, keeper)
    owner._guard()
    _locations(order["plan"]["body"], scope["target"])
    _calendar(owner, order, case, scope["target"])
    return host


def _scope(plan, trusted):
    p = s.read(plan, trusted)
    check(
        s.pin(trusted)
        and p["schema"] == VERSION
        and p["status"] == "PLAN_ONLY"
        and p["authority"] == "NONE"
        and s.dg(p["target"]) == p["scope"]
        and p["scenarios"] == [*FAULTS, *CUTS]
        and p["slots"] == sorted(s.journal.ROLES)
        and p["archive_seconds"] == duty.watch.intake._MAX_END_AGE_SECONDS
        and p["receiver_seconds"] == s.journal.RECEIVER_MAX_AGE_S
        and len(p["pairs"]) == len(p["days"]) - 1 >= 1,
        "DRILL_PLAN",
    )
    return p


def overlap(intake, plan, *, trusted, programme):
    """Consume native tape and 08c archive readers rather than supplied minute counts."""
    host = reopen(intake, plan, trusted=trusted, programme=programme)
    receipts = []
    origin = None
    for pair in _scope(plan, trusted)["pairs"]:
        packet = host.originals(pair["previous_ns"])
        row = s.read(packet, packet["sha256"])
        check(
            row["programme"] == programme
            and row["authority"] == "NONE"
            and row["status"] == "READBACK_ONLY"
            and row["minutes"] == pair["shared_minutes"] == 720
            and set(row["phases"]) == {"A", "B"}
            and all(
                r["count"] == 360 and r["minimum_reserve_ns"] > 0 for r in row["phases"].values()
            )
            and (origin is None or origin == row["origin"]),
            "DRILL_LOAD",
        )
        origin = row["origin"]
        receipts.append(packet["sha256"])
    return s.sealed(
        dict(
            status="READBACK_ONLY",
            authority="NONE",
            programme=programme,
            origin=origin,
            receipts=receipts,
            plan=trusted,
        )
    )


def restart(stage, *, intent, before, read):
    """Read both independent persistence views. Never infer absence from a failed lookup."""
    check(stage in STAGES and s.pin(intent) and s.pin(before), "DRILL_INTENT")
    results = []
    for location in ("primary", "independent"):
        row = read(location, stage, intent)
        check(
            type(row) is dict
            and set(row) == {"stage", "intent", "parent", "commits"}
            and row["stage"] == stage
            and row["intent"] == intent
            and row["parent"] == before
            and type(row["commits"]) is list
            and len(row["commits"]) <= 1
            and all(s.pin(x) for x in row["commits"]),
            "DRILL_UNCERTAIN",
        )
        results.append(s.sealed(row))
    check(results[0]["sha256"] == results[1]["sha256"], "DRILL_UNCERTAIN")
    commits = results[0]["body"]["commits"]
    return dict(
        status="READBACK_ONLY" if commits else "RECHECK_INTENT",
        intent=intent,
        parent=before,
        commit=commits[0] if commits else None,
        authority="NONE",
    )


def _exit_slots(packet, generation):
    body = supervision.read(packet, packet["sha256"])
    exits = body["exits"]
    check(
        body["schema"] == supervision.VERSION
        and body["generation"] == generation
        and s.pin(body["snapshot"])
        and body["authority"] == "NONE"
        and body["automatic_followup"] is False
        and len(exits) == 5
        and len({v["pid"] for v in exits}) == len({v["session"] for v in exits}) == 5
        and all(
            type(v["slot"]) is int
            and s.stamp(v["pid"])
            and type(v["returncode"]) is int
            and type(v["session"]) is str
            and v["session"]
            for v in exits
        ),
        "DRILL_EXITS",
    )
    return sorted(v["slot"] for v in exits)


def stop(plan, *, trusted, controller, witness):
    """Stop first, then require native child evidence even if the manager said yes."""
    scope = _scope(plan, trusted)
    generation = scope["target"]["generation_pin"]
    check(
        type(controller) is handover.GenerationStop and controller.confirmation == generation,
        "DRILL_GENERATION",
    )
    try:
        controller()
        check(
            type(witness) is supervision.ExitWitness
            and witness._stop is controller
            and controller.confirmed
            and controller.verify(generation) is True
            and witness.quiescent(generation),
            "DRILL_RUNNING",
        )
        receipt = witness.receipt()
        check(_exit_slots(receipt, generation) == scope["slots"], "DRILL_EXITS")
        return s.sealed(
            dict(
                plan=trusted,
                status="STOPPED",
                authority="NONE",
                checked_ns=duty.now(),
                receipt=receipt,
            )
        )
    except BaseException:
        # Never leave a positive manager flag behind if independent evidence failed.
        controller.confirmed = False
        raise


def _fault(fault, row, limits):
    evidence = row["observed"]
    if fault == "missing_folder":
        check(evidence == {"found": False} and evidence["found"] is False, "DRILL_FOLDER")
    elif fault == "empty_closure":
        check(evidence == {"receipts": []}, "DRILL_RECEIPTS")
    elif fault == "lost_heartbeat":
        check(
            s.stamp(evidence["expired_ns"])
            and limits["ready_ns"] <= evidence["expired_ns"] <= row["stop_ns"],
            "DRILL_HEARTBEAT",
        )
    elif fault == "examiner_down":
        check(evidence["completed"] is False and s.pin(evidence["intent"]), "DRILL_EXAMINER")
    elif fault == "late_archive":
        check(
            s.stamp(evidence["received_ns"])
            and row["still_ns"] + limits["archive_reserve_ns"]
            < evidence["received_ns"]
            <= row["known_ns"],
            "DRILL_ARCHIVE",
        )
    elif fault == "uncertain_delivery":
        check(evidence["ack"] is None and evidence["resubmitted"] is False, "DRILL_DELIVERY")
    elif fault == "lost_ack":
        check(
            s.pin(evidence["ack"])
            and evidence["attempts"] == [evidence["ack"]] * 2
            and evidence["receipts"] == [evidence["ack"]],
            "DRILL_ACK",
        )
    elif fault == "recipient_down":
        check(s.pin(evidence["pending"]) and evidence["ack"] is None, "DRILL_PENDING")
    elif fault == "veto":
        check(
            s.stamp(evidence["veto_ns"])
            and limits["ready_ns"] <= evidence["veto_ns"] <= row["stop_ns"]
            and evidence["later_starts"] == [],
            "DRILL_VETO",
        )
    else:
        check(
            fault == "still_running"
            and evidence["running"]
            and all(type(k) is int and k in s.journal.ROLES for k in evidence["running"]),
            "DRILL_RUNNING",
        )


def audit(plan, *, trusted, report, expected, originals, veto):
    """Review independently signed observations only. Never accept this as installation."""
    p = _scope(plan, trusted)

    def guard():
        check(veto() is False, "DRILL_VETO")

    guard()
    body = s.read(report, expected)
    limits = p["target"]
    check(
        set(body) == {"plan", "authority", "observations", "proof"}
        and body["plan"] == trusted
        and body["authority"] == "NONE"
        and set(body["observations"]) == set(p["scenarios"])
        and len(set(body["observations"].values())) == len(p["scenarios"]),
        "DRILL_REPORT",
    )
    q.trace._verify(
        limits["auditor"],
        p,
        VERSION,
        "auditor",
        body["observations"],
        body["proof"],
        limits["ready_ns"],
        duty.now(),
    )
    seen = set()
    stops = set()
    for fault, pin in body["observations"].items():
        guard()
        check(s.pin(pin), "DRILL_EVIDENCE")
        row = s.read(originals(pin), pin)
        check(
            row["plan"] == trusted
            and row["fault"] == fault
            and row["authority"] == "NONE"
            and s.pin(row["trial"])
            and row["trial"] not in seen
            and s.stamp(row["known_ns"])
            and limits["ready_ns"] <= row["known_ns"] <= body["proof"]["at_ns"]
            and row["starts_blocked"] is True
            and row["submitted"] is False
            and row["stop"] not in stops
            and s.pin(row["stop"]),
            "DRILL_OBSERVATION",
        )
        stopped = s.read(originals(row["stop"]), row["stop"])
        check(
            stopped["status"] == "STOPPED"
            and stopped["plan"] == trusted
            and stopped["authority"] == "NONE"
            and stopped["checked_ns"] == row["still_ns"]
            and _exit_slots(stopped["receipt"], limits["generation_pin"]) == p["slots"]
            and stopped["receipt"]["sha256"] not in stops,
            "DRILL_STOP",
        )
        stops.update([row["stop"], stopped["receipt"]["sha256"]])
        seen.add(row["trial"])
        check(
            row["generation"] == limits["generation_pin"]
            and s.stamp(row["stop_ns"])
            and s.stamp(row["still_ns"])
            and limits["ready_ns"] <= row["stop_ns"] <= row["still_ns"] <= row["known_ns"]
            and row["still_ns"] <= row["stop_ns"] + limits["stop_reserve_ns"]
            and row["stop_ns"] <= limits["shutdown_ns"]
            and row["known_ns"] <= limits["calendar_end_ns"],
            "DRILL_QUIESCENCE",
        )
        # A failed first check is not a stop receipt. A separate final observation is required.
        check(row["first_stop_confirmed"] is (fault != "still_running"), "DRILL_FIRST_STOP")
        if fault in FAULTS:
            check(row["status"] == FAULTS[fault], "DRILL_RESPONSE")
            _fault(fault, row, limits)
        else:
            stage = CUTS[fault]
            state = restart(
                stage,
                intent=row["intent"],
                before=row["parent"],
                read=lambda location, *_: row["views"][location],
            )
            check(
                row["status"]
                == state["status"]
                == ("READBACK_ONLY" if fault.endswith("/after") else "RECHECK_INTENT")
                and row["commit"] == state["commit"],
                "DRILL_RESTART",
            )
    guard()
    return s.sealed(
        dict(plan=trusted, observations=expected, status="REVIEW_ONLY", authority="NONE")
    )
