"""Only temporary keys, isolated checkout replies and a simulated service account."""

from dataclasses import replace
from types import SimpleNamespace
from copy import deepcopy
from pathlib import Path

import pytest
from nacl.signing import SigningKey

from scripts.ops import offline_schedule_operations_v1 as ops
from tests.learning import test_stunde_null_schedule_measurement_v1 as measurements
from tests.learning import test_stunde_null_supervision_v1 as supervisor
from tests.learning import test_stunde_null_schedule_providers_v1 as fixture
from tests.learning.test_stunde_null_schedule_continuity_v1 import (
    five as five,
    approved as approved,
    case as case,
    env as env,
    day as day,
    series as series,
    inbox as inbox,
    provision as provision,
    draft as draft,
    pair as pair,
    begin,
)
from tests.learning import test_stunde_null_schedule_commission_v1 as f
from tests.learning import test_stunde_null_schedule_progress_host_v1 as service
from tests.learning.test_stunde_null_schedule_evidence_v1 import (
    registered as registered,
    prepared as prepared,
    feed as feed,
    lab as lab,
    pressure as pressure,
    n1_path_reservation as n1_path_reservation,
)

s, duty = ops.s, ops.duty
pytestmark = pytest.mark.usefixtures("n1_path_reservation")


@pytest.fixture
def separate(monkeypatch, lab, request):
    hosts = []
    split = getattr(request, "param", False)
    if split:
        original = f.capacity.profile

        def profile(items):
            result = original(items)
            budget = Path(result["budget"])
            result["budget"] = str(budget.rename(budget.parent.parent / "ledger"))
            return result

        monkeypatch.setattr(f.capacity, "profile", profile)

    def make(parent, cycle):
        budget = parent / "budget"
        if split:
            budget = parent.parent / "ledger"
            parent = parent.parent / "custody"
            parent.mkdir(mode=0o700)
        t = service.setup(parent, budget, cycle)
        t.p.update(
            revision="f" * 40, until_ns=f.capacity.p.clock() + 10 * s.DAY, timeout_ns=5 * duty.NS
        )
        t.p["calendar"] = measurements.confirmation(
            cycle, t.p, f.capacity.p.clock(), f.capacity.entries(lab)[0]["universe"]
        )
        service.connect(t)
        t.reserve(True)
        t.host.provision()
        hosts.append(t)
        return t.start()

    service.register_only(monkeypatch)
    monkeypatch.setattr(f, "make", make)
    return hosts


def configure(t):
    now = duty.now()
    t.source["capacity"]["timing"]["start_ns"] = now + 30 * duty.NS
    for row in t.source["calendar"]["openings"]:
        draft = row["draft"]
        day = row["open_ns"]
        a = day + 3 * s.DAY + s.MIN
        iso = ops.evidence.q.ctx._iso
        row["window"].update(
            first_close=iso(a), search_at=iso(a + 380 * s.MIN), second_close=iso(a + 480 * s.MIN)
        )
        draft["preparation"]["freshness"]["xperp_source"] = ops.evidence.q.prep.fresh.BOOK_FIRST
        draft["windows"][str(day)] = dict(start=iso(a - s.DAY), end=iso(a - s.DAY + 959 * s.MIN))
    cap = t.source["capacity"]
    specs = {}
    for day in t.source["calendar"]["openings"]:
        key = str(day["open_ns"])
        spec = measurements.specimens(
            t.raw.root.parent / ("measure-" + key), cap["scope"], int(key)
        )
        specs[key] = [{k: spec[k] for k in ("roots", "readers", "expected")}]
    provider = ops.evidence.providers
    grant = t.archive.progress.grant["body"]
    fields = grant["calendar"]["body"]
    request = dict(
        calendar=t.source["calendar"],
        candidates=t.source["candidates"],
        terms={k: v for k, v in fields.items() if k not in ("days", "schema", "authority")},
    )
    pending = ops.Operations(lambda: t.veto).poll(calendar_request=request)
    assert pending["body"]["calendar"] == grant["calendar"]
    t.source["capacity"] = provider.measure(
        archive=t.archive,
        roster=provider.candidates(t.source["candidates"]),
        targets=cap["targets"],
        timing=cap["timing"],
        specimens=specs,
        veto=lambda: t.veto,
    )
    t.issue()
    t.row["originals"] = t.raw(t.catalogue)["body"]["originals"]
    t.register()


def targets(t, request, **changes):
    now = duty.now()
    auditor = SigningKey.generate()
    profile = t.values["capacity"]["timing"]["storage_profile"]
    root = Path(profile["office"]).parent
    limits = dict(
        cycle=t.archive.cycle,
        generation=1,
        request=request["request"],
        root=duty.storage._identity(str(root)),
        directory=t.directory.public,
        auditor=bytes(auditor.verify_key).hex(),
        ready_ns=now,
        start_reserve_ns=10 * duty.NS,
        stop_reserve_ns=s.MIN,
        archive_reserve_ns=s.MIN,
        shutdown_ns=now + 8 * s.DAY,
        calendar_end_ns=t.connection.grant["body"]["until_ns"] - 5 * duty.NS,
        authority="NONE",
    )
    if t.archive.root.parent != root:
        limits["external"] = dict(
            primary=duty.storage._identity(str(t.archive.root)),
            witness=duty.storage._identity(str(t.archive.witness)),
            budget=duty.storage._identity(profile["budget"]),
        )
    limits.update(changes)
    result = {}
    for native in request["roster"]:
        challenge = dict(limits, generation_pin=s.dg(["isolated", native]))
        reach = {}
        for role, secret in t.keys.items():
            key = bytes(secret.verify_key).hex()
            msg = ops.evidence.q.trace.message(challenge, ops.drill.VERSION, role, key, now)
            reach[role] = {key: dict(at_ns=now, signature=secret.sign(msg).signature.hex())}
        result[native] = s.sealed(dict(challenge, reachability=reach))
    return s.sealed(result)


@pytest.fixture
def run(separate, registered):
    t = registered
    configure(t)
    (h,) = separate
    t.connection = ops.Custody(
        t.pair,
        t.archive.trusted,
        h.packet,
        h.trusted,
        lambda raw: h.keys[1].sign(raw).signature.hex(),
        h.host.handle,
    )
    t.ops = ops.Operations(
        lambda: t.veto,
        t.connection,
        t.directory,
        t.raw,
        t.data,
        t.sigs,
        lambda cycle, generation: t.pin,
    )
    return t


@pytest.fixture
def calendar_request(monkeypatch):
    now = duty.now()
    monkeypatch.setattr(duty, "now", lambda: now)
    clock = dict(
        generation=1,
        revision="a" * 40,
        known_ns=now,
        until_ns=now + 10 * s.DAY,
        timeout_ns=5 * duty.NS,
        budget=["/", 1, 2],
    )
    native = "BTC-USDT-SWAP"
    contract = dict(
        native=native,
        instrument=duty.ready.products.slot(native).instrument_id,
        option={},
        funding=None,
    )
    original = measurements.confirmation(s.dg("cycle"), clock, now, [native])
    fields = original["body"]
    iso = ops.evidence.q.ctx._iso
    schedule = dict(lead_ns=s.MIN, advance_ns=s.MIN, openings=[])
    candidates = {}
    for d in fields["days"]:
        key = str(d["open_ns"])
        schedule["openings"].append(
            dict(
                open_ns=d["open_ns"],
                slot=d["slot"],
                constraints={},
                window=dict(
                    first_close=iso(d["first_close_ns"]),
                    second_close=iso(d["second_close_ns"]),
                    search_at=iso(d["search_ns"]),
                ),
                draft=dict(
                    journal=dict(lead_ns=d["journal_lead_ns"]),
                    windows={
                        key: dict(
                            start=iso(d["observation_start_ns"]), end=iso(d["observation_end_ns"])
                        )
                    },
                ),
            )
        )
        candidates[key] = dict(eligible=[native], contracts=[dict(contract)])
    terms = {k: v for k, v in fields.items() if k not in ("days", "schema", "authority")}
    return dict(calendar=schedule, candidates=candidates, terms=terms), original


def test_pre_issuance_calendar_is_review_only(calendar_request):
    request, original = calendar_request
    untouched = deepcopy(request)
    op = ops.Operations(lambda: False)
    first = op.poll(calendar_request=request)
    assert first == op.poll(calendar_request=deepcopy(request))
    assert request == untouched
    assert first["body"] == dict(
        schema=ops.VERSION,
        status="AWAITING_INDEPENDENT_CALENDAR",
        authority="NONE",
        source=s.dg(request),
        calendar=original,
    )
    assert op.poll()["body"]["status"] == "AWAITING_CUSTODY"
    with pytest.raises(ValueError, match="OPERATIONS_HANDOVER"):
        op.receive(first, trusted=first["sha256"], targets={}, expected={})
    with pytest.raises(ValueError, match="CONTROL_CALENDAR"):
        ops.admission.confirm(dict(calendar=first["body"]["calendar"]), None)
    request["terms"]["volumes"]["1"] += 1
    assert first["body"]["calendar"]["body"]["volumes"] == untouched["terms"]["volumes"]


@pytest.mark.parametrize(
    "fault",
    ["missing", "extra", "duplicated", "contract", "revision", "self_pin", "missing_window"],
)
def test_calendar_incomplete_or_self_approved_rejected(calendar_request, fault):
    request, _ = calendar_request
    days = request["candidates"]
    key = next(iter(days))
    if fault == "missing":
        days.pop(key)
    elif fault == "extra":
        days["0"] = days[key]
    elif fault == "duplicated":
        days[key]["eligible"] *= 2
    elif fault == "contract":
        days[key]["contracts"][0]["instrument"] = "unrelated"
    elif fault == "revision":
        request["terms"]["revision"] = "bad"
    elif fault == "missing_window":
        request["calendar"]["openings"][0]["draft"]["windows"].clear()
    else:
        request["terms"]["calendar_pin"] = s.dg("self")
    with pytest.raises(ValueError, match="CALENDAR|SUPPLIER"):
        ops.Operations(lambda: False).poll(calendar_request=request)


def test_read_calendar_review_requires_original_source_and_unmodified_offer(calendar_request):
    request, original = calendar_request
    source_pin = s.dg(request)
    offer = ops.Operations(lambda: False).poll(calendar_request=request)
    reader = ops.Operations(lambda: False)
    reviewed = reader.read_calendar_review(offer, request=deepcopy(request), source_pin=source_pin)
    assert reviewed["calendar"] == original
    assert reviewed["status"] == "AWAITING_INDEPENDENT_CALENDAR"
    assert reader.poll()["body"]["status"] == "AWAITING_CUSTODY"
    # Same roster, different contract details. The calendar itself does not bind options.
    changed = deepcopy(request)
    day = next(iter(changed["candidates"].values()))
    day["contracts"][0]["option"] = {"other": True}
    other = reader.poll(calendar_request=changed)
    assert other["body"]["calendar"] == original and other != offer
    with pytest.raises(ValueError, match="OPERATIONS_CALENDAR_SOURCE"):
        reader.read_calendar_review(other, request=changed, source_pin=source_pin)
    with pytest.raises(ValueError, match="SEAL"):
        reader.read_calendar_review(other, request=request, source_pin=source_pin)
    altered = s.sealed(dict(offer["body"], status="PLAN_ONLY"))
    with pytest.raises(ValueError, match="SEAL"):
        reader.read_calendar_review(altered, request=request, source_pin=source_pin)
    with pytest.raises(ValueError, match="OPERATIONS_CALENDAR_SOURCE"):
        reader.read_calendar_review(offer, request=request, source_pin=original["sha256"])


def test_changed_calendar_source_not_delivered(calendar_request):
    request, _ = calendar_request
    checks = []

    def veto():
        checks.append(True)
        if len(checks) == 2:
            request["terms"]["generation"] += 1
        return False

    with pytest.raises(ValueError, match="OPERATIONS_CALENDAR_CHANGED"):
        ops.Operations(veto).poll(calendar_request=request)


def test_calendar_guard_and_timing(calendar_request, monkeypatch):
    request, _ = calendar_request
    op = ops.Operations(lambda: False)
    with pytest.raises(ValueError, match="OPERATIONS_CALENDAR_REQUEST"):
        op.poll(calendar_request=request, targets={})
    with pytest.raises(ValueError, match="OPERATIONS_CALENDAR_REQUEST"):
        replace(op, custody=ops.Custody({}, "unused")).poll(calendar_request=request)
    for stops in ([True], [False, True]):
        with pytest.raises(ValueError, match="OPERATIONS_VETO"):
            replace(op, veto=iter(stops).__next__).poll(calendar_request=request)
    times = request["terms"]
    deadline = times["start_ns"] - times["limits"]["start_reserve_ns"]
    for now in (times["known_ns"] - 1, deadline):
        monkeypatch.setattr(duty, "now", lambda: now)
        with pytest.raises(ValueError, match="OPERATIONS_CALENDAR_TIME"):
            op.poll(calendar_request=request)
    monkeypatch.setattr(duty, "now", lambda: deadline - 1)
    assert op.poll(calendar_request=request)["body"]["authority"] == "NONE"


def test_no_self_assignment_or_start():
    op = ops.Operations(lambda: False)
    assert op.poll()["body"] == dict(
        status="AWAITING_CUSTODY", missing=["independent_origin"], authority="NONE"
    )
    with pytest.raises(ValueError, match="OPERATIONS_VETO"):
        replace(op, veto=lambda: True).poll()


@pytest.mark.parametrize("separate", [False, True], indirect=True)
def test_mac_to_idle_handoff(run, separate):
    t = run
    op = t.ops
    assert replace(op, custody=ops.Custody(t.pair, t.archive.trusted)).poll()["body"][
        "missing"
    ] == ["independent_progress"]
    assert replace(op, current=None).poll()["body"]["missing"] == ["current"]
    assert replace(op, current=lambda *_: None).poll()["body"]["missing"] == ["registration"]
    offer = op.poll()["body"]
    assert offer["status"] == "AWAITING_INDEPENDENT_INDEX"
    t.origin = offer["proposal"]["body"]["index"]
    t.pending = op.poll()
    t.expected = s.dg(t.pending["body"]["case"])
    for role in ops.inputs.api.mandates.ROLES:
        t.deliver(role)
    assert op.poll()["body"]["missing"] == ["independent_head"]
    t.active = t.expected
    box = fixture.inbox(t, "external")
    state = None

    def read(cycle, generation, identity):
        assert (
            cycle == t.archive.cycle
            and generation == 1
            and identity == t.pending["body"]["case"]["request"]
        )
        return state

    def retain(packet):
        s.publish_v1(box.root / (packet["sha256"] + ".json"), packet["body"])
        return packet["sha256"]

    request = op.advance(lookup=read, inbox=box)["body"]
    assert request["status"] == "AWAITING_12A"
    bundle = targets(t, request)
    options = dict(targets=bundle, expected=bundle["sha256"])
    state = (bundle["sha256"], None)
    with pytest.raises(ValueError, match="OPERATIONS_TARGET_LOST"):
        op.advance(lookup=read, inbox=box)
    retain(bundle)
    waiting = op.advance(lookup=read, inbox=box)["body"]
    assert waiting["status"] == "AWAITING_12A_READBACK"
    result = waiting["proposal"]
    report = result["body"]
    assert report["status"] == "PLAN_ONLY" and report["authority"] == "NONE"
    assert report["mapping"]["private"] == [1, 4, 2, 5]
    assert report["mapping"]["exits"] == [1, 2, 3, 4, 5]
    assert len(report["plans"]) == 2 and "native" not in report
    for plan in report["plans"].values():
        assert plan["body"]["archive_seconds"] == 600
        assert plan["body"]["receiver_seconds"] == 3600
        assert plan["body"]["pairs"][0]["shared_minutes"] == 720
        assert len(plan["body"]["scenarios"]) == 18
    cold = replace(op, current=lambda *_: pytest.fail("reissued"))
    state = (bundle["sha256"], result["sha256"])
    with pytest.raises(ValueError, match="OPERATIONS_PLAN_LOST"):
        cold.advance(lookup=read, inbox=box)
    retain(result)
    owner = cold.advance(lookup=read, inbox=box)
    versions = iter([state, None])
    with pytest.raises(ValueError, match="OPERATIONS_CHANGED"):
        cold.advance(lookup=lambda *_: next(versions), inbox=box)
    if "external" in next(iter(bundle["body"].values()))["body"]:
        order, _ = owner._request()
        grant = deepcopy(t.connection.grant["body"])
        approved = grant["calendar"]["body"]
        for reason, key, value in [
            ("MISMATCH", "occupied", [[1, 2]]),
            ("CAPACITY", "ceiling", dict(approved["ceiling"], overhead_ns=1)),
            ("VOLUME", "volumes", dict.fromkeys(approved["volumes"], 1)),
        ]:
            grant["calendar"] = s.sealed(dict(approved, **{key: value}))
            with pytest.raises(ValueError, match="CALENDAR_" + reason):
                ops.admission.match(order, grant, ops.evidence.q.ctx._at)
        target = next(iter(bundle["body"].values()))["body"]
        with pytest.raises(ValueError, match="CALENDAR_LIMITS"):
            ops.admission.match(
                order,
                t.connection.grant["body"],
                ops.evidence.q.ctx._at,
                dict(target, stop_reserve_ns=1),
            )
        assert (
            ops.drill.external_locations(order["plan"]["body"], target["root"])
            == target["external"]
        )
        chosen = next(iter(report["plans"].values()))

        def resume():
            ops.drill.reopen(
                t.reopen(), chosen, trusted=chosen["sha256"], programme=s.dg("missing")
            )

        with pytest.raises(ValueError, match="DRILL_REGISTERED"):
            resume()
        progress = t.archive.progress
        without_original = replace(t.archive, progress=replace(progress, grant=None))
        with pytest.raises(ValueError, match="DRILL_GRANT"):
            ops.drill.reopen(
                replace(t.reopen(), archive=without_original),
                chosen,
                trusted=chosen["sha256"],
                programme=s.dg("missing"),
            )
        for delta in (-1, 1, 5 * duty.NS - 1):
            mismatch = targets(t, request, calendar_end_ns=t.row["until_ns"] - 5 * duty.NS + delta)
            with pytest.raises(ValueError, match="DRILL_GRANT"):
                cold.poll(targets=mismatch, expected=mismatch["sha256"])
        bad = targets(t, request, external={})
        with pytest.raises(ValueError, match="DRILL_EXTERNAL"):
            cold.poll(targets=bad, expected=bad["sha256"])
    assert owner.trusted == report["request"]
    assert t.archive.lookup("commission/request") is None and not t.observations
    changed = deepcopy(result["body"])
    changed["mapping"]["private"].append(3)
    with pytest.raises(ValueError, match="OPERATIONS_CHANGED"):
        cold.receive(s.sealed(changed), trusted=s.dg(changed), **options)
    partial = dict(bundle["body"])
    partial.popitem()
    with pytest.raises(ValueError, match="OPERATIONS_ROSTER"):
        cold.poll(targets=s.sealed(partial), expected=s.dg(partial))
    duplicate = dict(bundle["body"])
    a, b = duplicate
    duplicate[a] = duplicate[b]
    with pytest.raises(ValueError, match="OPERATIONS_SCOPE"):
        cold.poll(targets=s.sealed(duplicate), expected=s.dg(duplicate))
    t.active = None
    with pytest.raises(ValueError, match="MANDATE"):
        cold.receive(result, trusted=result["sha256"], **options)


def test_wrong_generation_and_publication(run):
    t = run
    with pytest.raises(ValueError, match="OPERATIONS_BINDING"):
        replace(t.ops, directory=replace(t.directory, generation=2)).poll()
    t.row["revision"] = "e" * 40
    t.register()
    with pytest.raises(ValueError, match="OPERATIONS_REVISION"):
        t.ops.poll()
    assert t.archive.lookup("commission/mandate") is None and not t.observations


def test_original_appointments_remain_one_instrument(pair):
    t = pair
    scope = dict(days=[t.p, t.q], revision=t.revision)
    begin(t)
    t.clock.now = max(t.clock.now, t.q["start_ns"] / duty.NS + 1)
    t.step()
    t.clock.now += 2
    t.step()
    result = ops._appointments(t.host, scope, t.chosen["native"], t.chosen["instrument"])
    assert len(result) == 2 and len({row["term"] for row in result}) == 2
    for native, canonical in [("other", t.chosen["instrument"]), (t.chosen["native"], "other")]:
        with pytest.raises(ValueError, match="OPERATIONS_FIRST_CHOICE"):
            ops._appointments(t.host, scope, native, canonical)
    assert len(t.count) == 2


def test_manual_snapshot_no_scheduled_substitute(tmp_path, monkeypatch):
    p = supervisor.exercise(tmp_path, monkeypatch)
    args = supervisor.inputs(p, monkeypatch)
    with supervisor.sv._lease(p.root, p.schedule) as lease:
        supervisor.pulse(p, *lease, 7)
        seen = supervisor.watch.inspect(p.root, **args)["body"]
    native = seen["native"]
    roster = {native: seen["instrument"]}
    scope = dict(
        target=dict(generation_pin=seen["generation"], ready_ns=1, shutdown_ns=20 * duty.NS),
        revision=p.trust["revision"],
        slots=[1, 2, 3, 4, 5],
    )
    assert ops._exercise(seen, scope, roster).id == p.trust["batch"]["run"]
    with pytest.raises(ValueError, match="OPERATIONS_EXERCISE"):
        ops._exercise(seen, scope, {native: "foreign"})
    with pytest.raises(ValueError, match="OPERATIONS_MANUAL"):
        ops._exercise(
            dict(seen, run=s.journal.Run(17, scope["revision"], 5, 1).identity()), scope, roster
        )
    with pytest.raises(ValueError, match="OPERATIONS_SESSIONS"):
        ops._exercise(dict(seen, paths=seen["paths"][:4]), scope, roster)


def test_correlated_review_uses_only_bound_generation(pair, monkeypatch):
    # Test the joining rule. The signed exercise and the registration are tested separately.
    t = pair
    begin(t)
    t.clock.now += 2
    t.step()
    native = t.chosen["native"]
    now = duty.now() // duty.NS
    run = s.journal.Run(s.journal.MANUAL_BASE + 16, t.revision, now, 1)
    target = dict(
        ready_ns=1,
        generation=1,
        generation_pin=s.dg("g"),
        request=s.dg("r"),
        cycle=s.dg("c"),
        shutdown_ns=duty.now() + s.DAY,
    )
    plan = s.sealed(
        dict(
            target=target,
            scope=s.dg(target),
            revision=t.revision,
            schema=ops.drill.VERSION,
            authority="NONE",
            status="PLAN_ONLY",
            slots=[1, 2, 3, 4, 5],
            scenarios=[*ops.drill.FAULTS, *ops.drill.CUTS],
            archive_seconds=600,
            receiver_seconds=3600,
            days=[t.p, t.q],
            pairs=[{}],
            mandate=s.dg("mandate"),
        )
    )
    body = dict(
        schema=ops.VERSION,
        status="PLAN_ONLY",
        authority="NONE",
        roster={native: t.chosen["instrument"]},
        plans={native: plan},
        mapping=ops._mapping(),
        grant=s.dg("grant"),
        custody=s.dg("custody"),
        request=target["request"],
        cycle=target["cycle"],
        revision=t.revision,
        generation=1,
        mandate=plan["body"]["mandate"],
    )
    seen = dict(
        schema=ops.drill.supervision.VERSION,
        authority="NONE",
        generation=target["generation_pin"],
        parents=dict(generation=target["generation_pin"]),
        native=native,
        instrument=t.chosen["instrument"],
        run=run.identity(),
        case=s.dg("case"),
        contract=s.dg("contract"),
        resend_authorized=False,
        automatic_followup=False,
        training_allowed=False,
        productive_apply_authorized=False,
        as_of=now,
        observations_complete=True,
        paths=[
            dict(
                slot=k,
                session=run.session(k),
                surface=surface,
                role=role,
                status="TOPOLOGY_ONLY" if k == 3 else "OBSERVED",
            )
            for k, (surface, role) in ops.drill.supervision.roles.public._ROLES.items()
        ],
    )
    intake = SimpleNamespace(
        archive=SimpleNamespace(
            trusted=body["custody"], progress=SimpleNamespace(reservation=dict(grant=body["grant"]))
        )
    )

    def reopen(i, p, *, trusted, programme):
        assert i is intake and programme == t.host.trusted and trusted == plan["sha256"]
        return t.host

    monkeypatch.setattr(ops.drill, "reopen", reopen)

    def review():
        return ops.review(
            s.sealed(body),
            trusted=s.dg(body),
            intake=intake,
            programme=t.host.trusted,
            snapshot=s.sealed(seen),
            snapshot_pin=s.dg(seen),
        )["body"]

    actual = review()
    assert actual["status"] == "REVIEW_ONLY" and len(actual["appointments"]) == 1
    assert actual["generation"] == target["generation_pin"] and actual["manual_id"] == run.id
    assert not any(
        actual[k] for k in ("stop_confirmed", "load_confirmed", "learning_effect_confirmed")
    )
    by_slot = {p["slot"]: p for p in seen["paths"]}
    by_slot[3]["status"] = "PENDING"
    with pytest.raises(ValueError, match="OPERATIONS_SESSIONS"):
        review()
    by_slot[3]["status"] = "TOPOLOGY_ONLY"
    by_slot[1]["status"] = "PENDING"
    seen["observations_complete"] = False
    missing = review()
    assert missing["status"] == "AWAITING_EXERCISE" and missing["missing"] == [run.session(1)]
    seen["generation"] = s.dg("other")
    with pytest.raises(ValueError, match="OPERATIONS_EXERCISE"):
        review()


def test_grant_covers_entire_mandate_before_publication(run):
    t = run
    grant = t.connection.grant["body"]
    end = grant["until_ns"] - grant["timeout_ns"]
    for k, v in (
        ("known_ns", grant["known_ns"] - 1),
        ("until_ns", end),
        ("until_ns", grant["until_ns"] + 1),
    ):
        prior = t.row[k]
        t.row[k] = v
        t.register()
        with pytest.raises(ValueError, match="DRILL_GRANT_INTERVAL"):
            t.ops.poll()
        t.row[k] = prior
        assert t.archive.lookup("commission/mandate") is None
        assert t.archive.lookup("commission/request") is None
        assert not t.observations
    assert ops.drill.calendar_end(grant, dict(known_ns=grant["known_ns"], until_ns=end + 1)) == end


def test_separated_checkpoint_and_exact_locations(tmp_path):
    base = tmp_path.resolve()

    def private(name):
        p = base / name
        p.mkdir(mode=0o700)
        return duty.storage._identity(str(p))

    root = private("study")
    ids = {
        k: private(k)
        for k in ("budget", "primary", "witness", "handoff", "failure_custody", "checkpoints")
    }
    study = private("study/office")
    ticket = dict(
        locations={v[0]: [False, v] for v in [study, *ids.values()]},
        profile=dict(
            budget=ids["budget"][0], custody={k: ids[k][0] for k in ("primary", "witness")}
        ),
    )
    plan = dict(
        storage=s.sealed(ticket),
        handoff=dict(
            location=ids["handoff"],
            custody=dict(root=ids["failure_custody"], checkpoints=ids["checkpoints"]),
        ),
    )
    limits = dict(root=root, external=ids)
    ops.drill._locations(plan, limits)
    for k in ids:
        changed = deepcopy(ids)
        changed[k][1] += 1
        for bad in (changed, {label: v for label, v in ids.items() if label != k}):
            with pytest.raises(ValueError, match="DRILL_EXTERNAL"):
                ops.drill._locations(plan, dict(limits, external=bad))
    for bad in (dict(ids, extra=study), dict(ids, primary=ids["witness"], witness=ids["primary"])):
        with pytest.raises(ValueError, match="DRILL_EXTERNAL"):
            ops.drill._locations(plan, dict(limits, external=bad))
    other = private("unpriced")
    extra = deepcopy(ticket)
    extra["locations"][other[0]] = [False, other]
    with pytest.raises(ValueError, match="DRILL_ISOLATION"):
        ops.drill._locations(dict(plan, storage=s.sealed(extra)), limits)
    checkpoint = Path(ids["checkpoints"][0])
    original = checkpoint.rename(base / "retained")
    checkpoint.mkdir(mode=0o700)
    with pytest.raises(ValueError, match="DRILL_IDENTITY"):
        ops.drill._locations(plan, limits)
    checkpoint.rmdir()
    checkpoint.symlink_to(original, target_is_directory=True)
    with pytest.raises(ValueError, match="STORAGE_PATH"):
        ops.drill._locations(plan, limits)
    checkpoint.unlink()
    original.rename(checkpoint)
    checkpoint.chmod(0o750)
    with pytest.raises(ValueError, match="STORAGE_PATH"):
        ops.drill._locations(plan, limits)
    checkpoint.chmod(0o700)
    ops.drill._locations(plan, limits)
