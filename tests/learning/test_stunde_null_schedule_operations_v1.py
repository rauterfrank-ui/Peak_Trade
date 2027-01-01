"""Only temporary keys, isolated checkout replies and a simulated service account."""

from dataclasses import replace
from types import SimpleNamespace
from copy import deepcopy

import pytest
from nacl.signing import SigningKey

from scripts.ops import offline_schedule_operations_v1 as ops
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
def separate(monkeypatch, lab):
    hosts = []

    def make(parent, cycle):
        t = service.setup(parent, parent / "budget", cycle)
        t.p.update(revision="f" * 40, until_ns=f.capacity.p.clock() + 20 * s.DAY)
        service.connect(t)
        t.reserve(True)
        t.host.provision()
        hosts.append(t)
        return t.start()

    monkeypatch.setattr(ops.mac, "_service", lambda p: None)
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
    t.issue()
    t.row["originals"] = t.raw(t.catalogue)["body"]["originals"]
    t.register()


def targets(t, request):
    now = duty.now()
    auditor = SigningKey.generate()
    limits = dict(
        cycle=t.archive.cycle,
        generation=1,
        request=request["request"],
        root=duty.storage._identity(str(t.archive.root.parent)),
        directory=t.directory.public,
        auditor=bytes(auditor.verify_key).hex(),
        ready_ns=now,
        start_reserve_ns=10 * duty.NS,
        stop_reserve_ns=s.MIN,
        archive_reserve_ns=s.MIN,
        shutdown_ns=now + 8 * s.DAY,
        calendar_end_ns=now + 9 * s.DAY,
        authority="NONE",
    )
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


def test_no_self_assignment_or_start():
    op = ops.Operations(lambda: False)
    assert op.poll()["body"] == dict(
        status="AWAITING_CUSTODY", missing=["independent_origin"], authority="NONE"
    )
    with pytest.raises(ValueError, match="OPERATIONS_VETO"):
        replace(op, veto=lambda: True).poll()


def test_mac_to_idle_handoff(run):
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
