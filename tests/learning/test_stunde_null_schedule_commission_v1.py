"""Only private test folders, synthetic supplier data and simulated external approvals."""

import json
import sqlite3
from tests.ops import test_offline_trial_cycle_v1 as trial
from tests.learning import test_stunde_null_schedule_xperp_v1 as futures
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
import pytest
from nacl.signing import SigningKey
from scripts.ops import offline_schedule_commission_v1 as api
from tests.learning import test_stunde_null_schedule_qualification_v1 as fixture
from tests.learning.test_stunde_null_schedule_qualification_v1 import (
    five as five,
    approved as approved,
    case as case,
    env as env,
    day as day,
    n1_path_reservation as n1_path_reservation,
    series as series,
    inbox as inbox,
    provision as provision,
    draft as draft,
    pair as pair,
    prepared as prepared,
)
from tests.learning import test_stunde_null_schedule_capacity_v1 as capacity
from tests.learning.test_stunde_null_schedule_storage_v1 import pressure as pressure, lab as lab

pytestmark = pytest.mark.usefixtures("n1_path_reservation")
s, q, duty = api.s, api.q, api.duty
Archive = api.custody.Archive


def fake_keys(existing=None):
    return {
        role: (existing or {}).get(role) or SigningKey.generate() for role in api.mandates.ROLES
    }


def public(keys):
    return {role: [bytes(key.verify_key).hex()] for role, key in keys.items()}


def confirmations(case, keys, at):
    m = api.mandates
    proofs = {}
    for role in m.ROLES:
        key = public(keys)[role][0]
        msg = m.trace.message(case, m.VERSION, role, m.content(role, key, proofs), at)
        proofs[role] = {key: dict(at_ns=at, signature=keys[role].sign(msg).signature.hex())}
    return proofs


def confirmed(archive, packet, keys):
    m = api.mandates
    now = duty.now()
    case = m.challenge(
        packet["body"],
        archive,
        generation=1,
        origin=s.dg("test"),
        known_ns=now,
        until_ns=now + 10 * s.DAY,
        inputs_until_ns=now + s.DAY,
        keys=public(keys),
    )
    proof = s.sealed(dict(case=case, proofs=confirmations(case, keys, now)))
    pin = s.dg(case)
    ref = m.bind(
        archive,
        packet,
        proof,
        current=lambda cycle: pin,
        latest=lambda cycle: s.dg("test"),
        clock=duty.now,
        veto=lambda: False,
    )
    return api.Commission(archive, packet["sha256"], lambda: False, ref)


class Holder:
    """Temporary independent test peer. Never used as operational evidence."""

    def __init__(self, parent, cycle, key=None, *, create=True):
        self.key = key or SigningKey.generate()
        public = bytes(self.key.verify_key).hex()
        self.a, self.b = parent / "independent", parent / "witness"
        self.path = parent / "third.sqlite"
        if create:
            for folder in (self.a, self.b):
                folder.mkdir(mode=0o700)
        policy = api.custody._identity(self.a, self.b, cycle, public)
        proof = api.custody.proof
        self.binding = proof.scope(cycle, s.dg(policy), public)
        self.db = sqlite3.connect(
            self.path.as_uri() + ("?mode=rwc" if create else "?mode=rw"), uri=True, timeout=0
        )
        self.register = proof.Register(self.db, self.binding)
        if create:
            self.register.provision()
        self.register.audit()
        self.veto = False
        self.permitted = True
        self.client = proof.Progress(public, 5_000_000_000, self.exchange, lambda: self.veto)

    def start(self):
        return Archive.initialize(
            self.a, self.b, self.binding["cycle"], guard=lambda: None, progress=self.client
        )

    def authorize(self, state, phase, item):
        return self.permitted

    def exchange(self, query):
        return api.custody.proof.answer(
            query,
            register=self.register,
            authorize=self.authorize,
            inspect=lambda state, item: api.custody.inspect(self.a, self.b, state, item),
            sign=lambda raw: self.key.sign(raw).signature.hex(),
            veto=lambda: self.veto,
        )


def make(parent, cycle):
    return Holder(parent, cycle).start()


def bind_day(a):
    keys = fake_keys()
    pairs = {role: public(keys)[role][0] for role in ("author", "witness")}
    journal = dict(keys={name: pairs for name in q.ready.study.CHANNELS})
    order = dict(
        custody=a.trusted,
        authority="NONE",
        roles=list(keys),
        revision="b" * 40,
        entries=[dict(draft=dict(journal=journal))],
    )
    return confirmed(a, s.sealed(order), keys)


def budget(profile, a):
    profile["custody"] = dict(
        primary=str(a.root), witness=str(a.witness), primary_bytes=2**24, witness_bytes=2**23
    )


def test_separated_custody(tmp_path):
    a = make(tmp_path.resolve(), s.dg(1))
    first = s.sealed(dict(status="held"))
    pin = first["sha256"]
    key = "qualification/" + s.dg("request")
    a.retain(first, trusted=pin)
    a.attest(key, pin)
    reopened = replace(a)
    assert reopened.original(reopened.lookup(key)) == first
    with pytest.raises(ValueError, match="ESCROW_CONFLICT"):
        other = s.sealed(dict(status="replacement"))
        a.retain(other, trusted=other["sha256"])
        a.attest(key, other["sha256"])
    with pytest.raises(ValueError, match="ESCROW_IDENTITY"):
        replace(a, trusted=s.dg(2)).lookup(key)
    with pytest.raises(ValueError, match="STORAGE_PATH"):
        (a.root / "PAUSE").touch()
        a.lookup(key)
    (a.root / "PAUSE").unlink()
    a._address(key)[1].unlink()
    with pytest.raises(ValueError, match="ESCROW_PARTIAL"):
        a.lookup(key)
    with pytest.raises(ValueError, match="ESCROW_PARTIAL"):
        a.attest(key, pin)
    a._object(pin).unlink()
    with pytest.raises(FileNotFoundError):
        reopened.original(pin)


def test_independent_checkpoint(tmp_path):
    a = make(tmp_path.resolve(), s.dg("cycle"))
    bind_day(a)
    a.checkpoint("123", 0, None, s.dg(1))
    assert replace(a).heads("123") == (1, s.dg(1))
    with pytest.raises(ValueError, match="ESCROW_PARENT"):
        a.checkpoint("123", 1, s.dg(9), s.dg(2))
    a.checkpoint("123", 1, s.dg(1), s.dg(2))
    (a.witness / "head-123-1").unlink()
    with pytest.raises(FileNotFoundError):
        a.heads("123")


@pytest.fixture
def commissioned(prepared, pressure, monkeypatch):
    t = prepared
    parent = t.office.parent
    profile = dict(
        days={},
        cycle=s.dg("cycle"),
        basis=s.dg("test-only"),
        office=str(t.office),
        vault=str(t.vault),
        bytes=dict.fromkeys(duty.storage.BOUNDS, 2**20),
    )
    for k in ("effects", "budget"):
        path = parent / k
        path.mkdir(mode=0o700)
        profile[k] = str(path)
    items, terms = [], {}
    for root, entry in ((t.folder, t.plan), (t.other, t.second)):
        spec = entry["study"]
        [key] = spec["windows"]
        profile["days"][key] = str(root)
        terms[key] = dict(
            series=entry["series"],
            windows=entry["windows"],
            comparison=t.bodies[len(items)]["comparison"],
        )
        items.append(
            dict(
                root=str(parent / ("archive-" + key)),
                draft=spec,
                universe=sorted(spec["qualification"]["days"][key]),
                constraints=dict(minimum=1, before_ns=int(key)),
            )
        )
    t.archive = make(parent, profile["cycle"])
    budget(profile, t.archive)

    def plan(entries, *, storage_profile, history):
        rows = [dict(day=key, estimate=dict(packets=2)) for key in terms]
        body = dict(
            status="PLAN_ONLY",
            start_ns=duty.now(),
            latest_start_ns=duty.now() + s.DAY,
            finish_ns=duty.now(),
            authority="NONE",
            inputs=s.dg(entries),
            days=rows,
            window_method=q.prep.fresh.WINDOWS,
        )
        body["storage"] = duty.storage.project(entries, body, storage_profile)
        return s.sealed(body)

    t.calls = []

    def supply(entries, packet, *, trusted, heads, checkpoint, guard, **kw):
        assert trusted == packet["sha256"] and not any(heads.values())
        guard()
        ticket = packet["body"]["storage"]
        duty.storage._access(ticket, create=True)
        results = []
        for entry in entries:
            study = deepcopy(entry["draft"])
            [key] = study["windows"]
            study["storage"] = ticket
            checkpoint(key, s.dg(key))
            results.append(
                dict(
                    head=s.dg(key),
                    status="PROPOSAL_ONLY",
                    study=study,
                    result=dict(preparation=study["preparation"]),
                )
            )
        t.calls.append(trusted)
        return dict(authority="NONE", programme=trusted, status="PROPOSAL_ONLY", days=results)

    monkeypatch.setattr(api.boot, "plan_studies", plan)
    monkeypatch.setattr(api.boot, "provision_studies", supply)
    packet = api.proposal(
        items,
        terms,
        revision=t.revision,
        release="fixture",
        roles=t.bodies[0]["roles"],
        archive=t.archive,
        timing=dict(storage_profile=profile),
    )
    t.signers = fake_keys(t.keys)
    t.owner = confirmed(t.archive, packet, t.signers)

    def provide(request, missing):
        assert request["body"]["request"] == t.owner.trusted
        t.packet = t.archive._load("commission/previews")
        for entry, original in zip(t.packet["body"]["days"], t.bodies, strict=True):
            fixture.sign(t, entry, original)
            packet = s.sealed(original)
            if original["address"] in missing:
                t.archive.retain(packet, trusted=packet["sha256"])
                for key, digest in q.anchors(entry["preview"]["body"], original).items():
                    t.archive.attest(key, digest)
                api.deposit(
                    t.archive,
                    t.owner.trusted,
                    address=original["address"],
                    packet=packet,
                    trusted=packet["sha256"],
                )

    t.provide = provide
    return t


def test_request_to_consumer(commissioned):
    t = commissioned
    waiting = t.owner.advance(wait_until=None, provide=lambda *_: None)
    assert waiting["body"]["status"] == "AWAITING_ORIGINALS"
    assert not list(t.office.iterdir()) and not t.count
    owner = replace(t.owner, archive=replace(t.archive))
    reviewed = owner.coordinate(wait_until=None, provide=t.provide, authorize=lambda _: None)
    assert reviewed["body"]["status"] == "REVIEW_ONLY" and len(t.calls) == 1
    assert not list(t.office.iterdir()) and not list(t.vault.iterdir())
    pin = reviewed["body"]["programme"]
    with pytest.raises(ValueError, match="COMMISSION_APPROVAL"):
        owner.admit(approved=t.owner.trusted, approval=t.approval)
    with pytest.raises(ValueError, match="DUTY_OPERATOR"):
        owner.admit(approved=pin, approval=None)
    host = owner.coordinate(wait_until=None, provide=None, authorize=lambda _: (pin, t.approval))
    assert len(host._plan()["days"]) == 2 and not t.count
    with pytest.raises(ValueError, match="ESCROW_RECEIPT_KEY"):
        host.keeper.keep("release/" + t.revision, s.dg("forbidden"))
    again = replace(owner).admit(approved=pin, approval=t.approval)
    assert again._plan() == host._plan() and not t.count
    t.clock.now = max(t.clock.now, t.p["start_ns"] / duty.NS + 1)
    t.host = again
    assert t.step()[0]["status"] in ("WAIT_SIGNAL", "WAIT_CALENDAR")
    assert len(t.count) == 1


def test_no_self_approval(commissioned):
    t = commissioned
    with pytest.raises(ValueError, match="COMMISSION_VETO"):
        replace(t.owner, veto=lambda: True).advance(wait_until=None, provide=t.provide)
    assert not t.calls
    t.bodies[1]["roles"]["reader"] = t.bodies[1]["roles"]["author"]
    with pytest.raises(ValueError, match="COMMISSION_ASSIGNMENT"):
        t.owner.advance(wait_until=None, provide=t.provide)
    assert not list(t.office.iterdir()) and t.archive.lookup("programme") is None


def test_interrupted_registration(commissioned, monkeypatch):
    t = commissioned
    pin = t.owner.advance(wait_until=None, provide=t.provide)["body"]["programme"]
    write = duty._write

    def interrupt(base, name, value, guard):
        if base == t.office and name == "programme.json":
            raise InterruptedError
        write(base, name, value, guard)

    monkeypatch.setattr(duty, "_write", interrupt)
    with pytest.raises(InterruptedError):
        t.owner.admit(approved=pin, approval=t.approval)
    assert (t.vault / "programme.json").exists() and not (t.office / "programme.json").exists()
    monkeypatch.setattr(duty, "_write", write)
    queue = t.office / duty.dispatch._FILE
    identity = queue.stat().st_ino
    host = replace(t.owner).admit(approved=pin, approval=t.approval)
    assert queue.stat().st_ino == identity and len(host._plan()["days"]) == 2
    (t.office / "programme.json").unlink()
    with pytest.raises((ValueError, FileNotFoundError)):
        t.owner.admit(approved=pin, approval=t.approval)
    assert not (t.office / "programme.json").exists() and not t.count


def test_real_joint_provision_restart(lab, pressure, monkeypatch):
    # The capacity lab supplies market pages but deliberately lacks signed day duties.
    # Run the real planner, booking, acquisitions, restart and delivery to the preview boundary.
    _, _, observations, wake = lab
    monkeypatch.setattr(duty, "now", capacity.p.clock)
    items = capacity.entries(lab)
    keys = fake_keys()
    for entry in items:
        entry["draft"]["journal"]["keys"] = {
            channel: {r: public(keys)[r][0] for r in ("author", "witness")}
            for channel in q.ready.study.CHANNELS
        }
    profile = capacity.profile(items)
    archive = make(Path(profile["office"]).parent, profile["cycle"])
    roles = {k: k for k in ("author", "witness", "supervisor", "reader", "custodian")}
    revision = "b" * 40
    budget(profile, archive)
    engine = json.loads(s.CONFIG.read_bytes())["engine"]
    comparison = dict(
        criteria=q.comparison_criteria(0.25),
        baseline={},
        split=[720, 360, 360],
        stress=trial.POLICY,
        strategy=engine["economic_evaluation_v1"]["strategy_params"],
        risk=engine["risk"],
        costs=engine["backtest"],
    )
    criteria = {k: s.dg(v) for k, v in comparison["criteria"].items()}
    terms = {}
    for day in profile["days"]:
        first = int(day) + 4 * s.DAY
        window = dict(
            first_close=q.ctx._iso(first),
            search_at=q.ctx._iso(first + 361 * s.MIN),
            second_close=q.ctx._iso(first + 364 * s.MIN),
            extra_fast=7,
            tolerance=0.1,
        )
        terms[day] = dict(
            series=dict(
                first_open_ns=int(day),
                revision=revision,
                baseline=s.dg({}),
                lead_ns=s.MIN,
                advance_ns=s.MIN,
                days=[dict(slot=5, criteria=criteria, stress=trial.POLICY)],
            ),
            windows={day: window},
            comparison=comparison,
        )
    packet = api.proposal(
        items,
        terms,
        revision=revision,
        release="test",
        roles=roles,
        archive=archive,
        timing=dict(
            start_ns=capacity.p.clock(),
            occupied=[],
            overhead_ns=capacity.NS,
            replay_ns=capacity.NS // 100,
            storage_profile=profile,
        ),
    )
    owner = confirmed(archive, packet, keys)
    monkeypatch.setattr(q, "_release", lambda r, v: None)

    class Stop(Exception):
        pass

    save = Archive.checkpoint

    def interrupt(self, *args):
        save(self, *args)
        if len(observations) == 3:
            raise Stop

    monkeypatch.setattr(Archive, "checkpoint", interrupt)
    with pytest.raises(Stop):
        owner.advance(wait_until=wake, provide=None)
    monkeypatch.setattr(Archive, "checkpoint", save)

    def inspect(order, profile, entries):
        assert len(entries) == 2 and len(observations) == 16
        for key, (path, offer, pin) in zip(profile["days"], entries, strict=True):
            assert path == Path(profile["days"][key])
            study = s.read(offer, pin)["study"]
            assert study["storage"] == order["plan"]["body"]["storage"]
            assert study["preparation"]["calibration"]["source"]
            assert archive.heads(key)[1]
        raise Stop

    monkeypatch.setattr(api, "_propose", inspect)
    with pytest.raises(Stop):
        replace(owner, archive=replace(archive)).advance(wait_until=wake, provide=None)
    assert len(observations) == 16 and archive.lookup("programme") is None


def test_invalid_inputs_before_supply(commissioned):
    t = commissioned
    order = t.archive.original(t.owner.trusted)["body"]

    def reject(item, reason):
        packet = s.sealed(item)
        t.archive.retain(packet, trusted=packet["sha256"])
        bad = replace(t.owner, trusted=packet["sha256"])
        with pytest.raises(ValueError, match=reason):
            bad.advance(wait_until=None, provide=t.provide)

    item = deepcopy(order)
    item["roles"]["reader"] = item["roles"]["author"].upper()
    reject(item, "COMMISSION_ROLES")
    item = deepcopy(order)
    day = next(iter(item["terms"]))
    item["terms"][day]["comparison"]["criteria"]["minimum_edge"]["minimum"] = 0
    reject(item, "QUAL_COMPARISON")
    item = deepcopy(order)
    item["terms"][day]["windows"][day]["tolerance"] = -1
    reject(item, "RESEARCH_GRID")
    assert not t.calls and not list(t.office.iterdir())


def test_missing_anchor_late_and_wrong_delivery(commissioned):
    t = commissioned
    waiting = t.owner.advance(wait_until=None, provide=lambda *_: None)["body"]
    assert len(waiting["missing"]) == 2
    t.packet = t.archive._load("commission/previews")
    entry = t.packet["body"]["days"][0]
    body = t.bodies[0]
    fixture.sign(t, entry, body)

    def deliver(original, address):
        packet = s.sealed(original)
        api.deposit(
            t.archive, t.owner.trusted, address=address, packet=packet, trusted=packet["sha256"]
        )

    with pytest.raises(ValueError, match="COMMISSION_ADDRESS"):
        deliver(body, "qualification/" + s.dg("wrong"))
    with pytest.raises(ValueError, match="COMMISSION_TIME"):
        deliver(dict(body, known_ns=duty.now() + 1), body["address"])
    with pytest.raises(ValueError, match="COMMISSION_ANCHOR"):
        deliver(body, body["address"])
    assert t.archive.lookup(body["address"]) is None
    t.clock.now = entry["preview"]["body"]["development_ns"] / duty.NS + 1
    with pytest.raises(ValueError, match="DUTY_LATE"):
        t.owner.advance(wait_until=None, provide=t.provide)
    assert len(t.calls) == 1 and not list(t.office.iterdir())


def test_no_queue_replacement_after_crash(commissioned, monkeypatch):
    t = commissioned
    pin = t.owner.advance(wait_until=None, provide=t.provide)["body"]["programme"]
    old = duty.dispatch.register

    def crash(*args):
        old(*args)
        raise InterruptedError

    monkeypatch.setattr(duty.dispatch, "register", crash)
    with pytest.raises(InterruptedError):
        t.owner.admit(approved=pin, approval=t.approval)
    queue = t.office / duty.dispatch._FILE
    with duty.dispatch._open(queue) as db, db:
        db.execute("UPDATE pacing SET last_ns=1")
    with pytest.raises(ValueError, match="REQUEST_ALREADY_USED"):
        t.owner.admit(approved=pin, approval=t.approval)
    queue.unlink()
    with pytest.raises(FileNotFoundError):
        t.owner.admit(approved=pin, approval=t.approval)
    assert not queue.exists() and t.archive.lookup("programme") is None


def test_capacity_includes_custody(commissioned):
    t = commissioned
    order = t.archive.original(t.owner.trusted)["body"]
    timing = dict(order["plan"]["body"])
    ticket = timing.pop("storage")["body"]
    profile = deepcopy(ticket["profile"])
    escrow = profile.pop("custody")
    baseline = duty.storage.project(order["entries"], timing, profile)["body"]
    b = profile["bytes"]
    assert sum(ticket["volumes"].values()) - sum(baseline["volumes"].values()) == (
        escrow["primary_bytes"] + escrow["witness_bytes"] + 2 * (b["staging"] + b["recovery"])
    )
    profile["custody"] = dict(escrow, primary_bytes=0)
    with pytest.raises(ValueError, match="STORAGE_CUSTODY"):
        duty.storage.project(order["entries"], timing, profile)
    profile["custody"] = dict(escrow, witness=escrow["primary"])
    with pytest.raises(ValueError, match="STORAGE_OVERLAP"):
        duty.storage.project(order["entries"], timing, profile)


def test_previous_assignment_cannot_drift(commissioned):
    t = commissioned
    waiting = t.owner.advance(wait_until=None, provide=lambda *_: None)["body"]
    assert waiting["status"] == "AWAITING_ORIGINALS"
    day = str(t.p["open_ns"])
    index, head = t.archive.heads(day)
    t.archive.checkpoint(day, index, head, s.dg("other"))
    with pytest.raises(ValueError, match="COMMISSION_CHANGED"):
        t.owner.advance(wait_until=None, provide=t.provide)
    assert len(t.calls) == 1 and not list(t.office.iterdir())


def test_no_stale_authorization(commissioned):
    t = commissioned
    review = t.owner.advance(wait_until=None, provide=t.provide)
    row = review["body"]["days"][0]
    t.archive._object(row["qualification"]).unlink()
    with pytest.raises(FileNotFoundError):
        t.owner.coordinate(wait_until=None, provide=None, authorize=lambda *_: pytest.fail("stale"))
    assert not list(t.office.iterdir()) and t.archive.lookup("programme") is None


def test_busy_custody_stops(tmp_path):
    a = make(tmp_path.resolve(), s.dg("busy"))
    with a._lock(True):
        with pytest.raises(ValueError, match="ESCROW_BUSY"):
            replace(a).lookup("programme")
    assert a.lookup("programme") is None


def test_first_future_terms_only_from_supply(commissioned):
    t = commissioned
    order = t.archive.original(t.owner.trusted)["body"]
    plan = order["plan"]["body"]
    values = []
    for item in order["entries"]:
        draft = item["draft"]
        (day,) = draft["windows"]
        native = futures.NATIVE
        item["universe"] = [native]
        draft["qualification"]["days"][day] = {native: {}}
        draft["journal"]["funding"][day] = {native: None}
        study = deepcopy(draft)
        study["storage"] = plan["storage"]
        terms = {native: dict(xperp=futures.venue())}
        study["qualification"]["days"][day] = deepcopy(terms)
        values.append(
            dict(
                status="PROPOSAL_ONLY",
                study=study,
                result=dict(preparation=study["preparation"], options=terms),
            )
        )
    plan["inputs"] = s.dg(api.calendar(order["entries"], order["terms"])[0])
    order["plan"] = s.sealed(plan)
    profile = api._layout(order, t.archive)
    result = dict(authority="NONE", programme=order["plan"]["sha256"], days=values)
    assert len(api._offers(order, profile, result)) == 2
    values[0]["study"]["journal"]["lead_ns"] += 1
    with pytest.raises(ValueError, match="COMMISSION_DRAFT"):
        api._offers(order, profile, result)
    values[0]["result"]["options"][native]["xperp"]["expTime"] = "1"
    with pytest.raises(ValueError, match="SCHEDULE_XPERP"):
        api._offers(order, profile, result)
    first = next(iter(order["terms"].values()))
    first["series"]["days"][0]["stress"]["alpha"] = 2
    first["comparison"]["stress"]["alpha"] = 2
    with pytest.raises(ValueError, match="STRESS"):
        api._layout(order, t.archive)


def test_exact_common_booking_boundary(commissioned):
    t = commissioned
    order = t.archive.original(t.owner.trusted)["body"]
    requested = order["entries"]
    terms = order["terms"]
    for row in terms.values():
        row["series"]["lead_ns"] += duty.NS - 1
    original = deepcopy(requested)
    priced, grid = api.calendar(requested, terms)
    last = grid["latest_preview_ns"]
    development = grid["days"][0]["development_ns"]
    assert last < development and (last // duty.NS + 1) * duty.NS < development
    assert ((last + 1) // duty.NS + 1) * duty.NS >= development
    assert all(i["constraints"]["before_ns"] == last for i in priced)
    assert requested == original and grid["authority"] == "NONE"
    invalid = deepcopy(requested)
    invalid[1]["constraints"]["before_ns"] = int(sorted(terms)[1]) + 1
    with pytest.raises(ValueError, match="COMMISSION_DAY"):
        api.calendar(invalid, terms)
    requested[0]["constraints"]["before_ns"] = last - s.MIN
    assert api.calendar(requested, terms)[0][0]["constraints"]["before_ns"] == last - s.MIN
    for row in terms.values():
        row["series"]["advance_ns"] = 1
    with pytest.raises(ValueError, match="COMMISSION_BOOKING"):
        api.calendar(requested, terms)


def test_shared_grid_before_capture(commissioned):
    t = commissioned
    order = t.archive.original(t.owner.trusted)["body"]
    items, terms = order["entries"], order["terms"]
    start = int(next(iter(terms))) + 3 * s.DAY + s.MIN
    for i, entry in enumerate(items):
        draft = entry["draft"]
        (day,) = draft["windows"]
        at = start + i * s.DAY
        window = terms[day]["windows"][day]
        window.update(
            first_close=q.ctx._iso(at),
            search_at=q.ctx._iso(at + 380 * s.MIN),
            second_close=q.ctx._iso(at + 480 * s.MIN),
        )
        draft["preparation"].setdefault("freshness", {})["xperp_source"] = q.prep.fresh.BOOK_FIRST
        draft["windows"][day] = dict(
            start=q.ctx._iso(at - s.DAY), end=q.ctx._iso(at - s.DAY + 959 * s.MIN)
        )
    _, grid = api.calendar(items, terms)
    (pair,) = grid["pairs"]
    assert pair["A_ns"] == start and pair["B_ns"] == start + 480 * s.MIN
    closes = {
        pair[k] + i * s.MIN for k in ("A_ns", "B_ns") for i in range(pair["closes_per_window"])
    }
    assert len(closes) == pair["shared_minutes"] == 720
    window = terms[str(grid["days"][0]["open_ns"])]["windows"][str(grid["days"][0]["open_ns"])]
    window["second_close"] = q.ctx._iso(start + 601 * s.MIN)
    with pytest.raises(ValueError, match="ORIGINAL_GRID"):
        api.calendar(items, terms)
    window["second_close"] = q.ctx._iso(start + 480 * s.MIN)
    window["first_close"] = q.ctx._iso(start + s.MIN)
    with pytest.raises(ValueError, match="ORIGINAL_GRID"):
        api.calendar(items, terms)
    assert not t.calls
