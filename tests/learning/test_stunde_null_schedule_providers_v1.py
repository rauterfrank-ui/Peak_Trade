"""Ephemeral S4 sources, private mirrors, simulated owner decisions. No operating proof."""

from copy import deepcopy
from contextlib import ExitStack
import subprocess
from dataclasses import replace
from nacl.signing import SigningKey
import pytest

from scripts.ops import offline_schedule_confirmations_v1 as auth
from scripts.ops import offline_schedule_providers_v1 as providers
from scripts.ops import offline_schedule_rehearsal_v1 as drill
from tests.learning.test_stunde_null_schedule_mandate_v1 import (
    lab as lab,
    pressure as pressure,
    n1_path_reservation as n1_path_reservation,
    feed as feed,
)

pytestmark = pytest.mark.usefixtures("n1_path_reservation")
s, duty, m, inputs = auth.s, auth.duty, auth.m, auth.inputs


def inbox(t, name):
    root = t.archive.root.parent / name
    root.mkdir(mode=0o700)
    return inputs.Inbox(root, duty.storage._identity(str(root)))


@pytest.fixture
def prepared(feed):
    t = feed
    t.data = inbox(t, "supplies")
    t.sigs = inbox(t, "responses")
    t.raw = inbox(t, "originals")
    t.veto = False

    def veto():
        return t.veto

    t.supplier = providers.Suppliers(t.archive, t.raw, lambda _: t.catalogue, t.data, veto)
    policy = t.values["comparison"]
    reasons = policy["rationale"]
    source = dict(
        comparison=dict(
            baseline=policy["baseline"],
            edge=dict(policy["minimum_edge"], reason=reasons["minimum_edge"]),
            stress={k: dict(value=v, reason=reasons[k]) for k, v in policy["stress"].items()},
        )
    )
    source["candidates"] = {}
    for day, roster in t.values["candidates"].items():
        rows = []
        for native in roster["universe"]:
            rows.append(
                dict(
                    native=native,
                    instrument=duty.ready.products.slot(native).instrument_id,
                    option=roster["options"][native],
                    funding=roster["funding"][native],
                )
            )
        source["candidates"][day] = dict(eligible=roster["universe"], contracts=rows)
    grid = t.values["calendar"]
    openings = [
        dict(row, open_ns=grid["first_open_ns"] + i * s.DAY) for i, row in enumerate(grid["days"])
    ]
    source["calendar"] = dict(
        lead_ns=grid["lead_ns"], advance_ns=grid["advance_ns"], openings=openings
    )
    cap = t.values["capacity"]
    measured = cap["measurement"]
    bounds = {k: measured[k] for k in ("bytes", *providers.COSTS)}
    reserve = dict(bytes=dict.fromkeys(bounds["bytes"], 0), **dict.fromkeys(providers.COSTS, 0))
    reserve["replay_ns"] = 3
    source["capacity"] = dict(
        targets=cap["targets"],
        timing=cap["timing"],
        scope=measured["scope"],
        samples=[
            dict(
                known_ns=duty.now() - 1,
                scope=measured["scope"],
                observed=dict(bounds, replay_ns=bounds["replay_ns"] + 7),
            ),
            dict(known_ns=duty.now(), scope=measured["scope"], observed=bounds),
        ],
        reserve=reserve,
    )
    t.source = source

    def put(body):
        pin = s.dg(body)
        s.publish_v1(t.raw.root / (pin + ".json"), body)
        return pin

    def issue():
        refs = {}
        for name, value in source.items():
            body = t.files[t.index["sources"][name]]["body"]
            refs[name] = put(dict(body, value=value))
        index = {k: v for k, v in t.index.items() if k != "sources"}
        t.catalogue = put(dict(index, originals=refs, schema=providers.VERSION))

    t.issue = issue
    t.issue()
    t.control = SigningKey.generate()

    def exchange(query, deadline):
        def lookup(cycle, generation):
            assert cycle == t.archive.cycle and generation == 1
            return dict(index=t.origin, case=t.active)

        return auth.answer(
            query, lookup=lookup, sign=lambda msg: t.control.sign(msg).signature.hex(), veto=veto
        )

    t.directory = auth.Directory(
        t.archive.cycle, 1, bytes(t.control.verify_key).hex(), duty.NS, exchange, veto
    )

    def reopen():
        return t.directory.intake(replace(t.archive), supplies=t.data, signatures=t.sigs)

    t.reopen = reopen

    def offer():
        receipt = t.supplier.supply()["body"]
        t.origin = receipt["index"]
        t.pending = reopen().poll()
        t.expected = s.dg(t.pending["body"]["case"])
        assert t.pending["body"]["proposal"]["sha256"] == receipt["request"]
        return receipt

    t.publish = offer

    def deliver(role, sign=None):
        def actor(key, msg):
            assert key == bytes(t.keys[role].verify_key).hex()
            return t.keys[role].sign(msg).signature.hex()

        return auth.deliver(
            t.pending,
            role=role,
            expected=t.expected,
            directory=t.directory,
            signatures=t.sigs,
            sign=actor if sign is None else sign,
        )

    t.deliver = deliver

    def confirmed():
        offer()
        for role in m.ROLES:
            deliver(role)
        assert reopen().poll()["body"]["missing"] == ["independent_head"]
        t.active = t.expected
        return reopen().poll()

    t.confirm = confirmed
    return t


def test_providers_through_existing_commission(prepared):
    t = prepared
    owner = t.confirm()
    order, _ = owner._request()
    assert t.reopen().poll().trusted == owner.trusted
    assert t.data(t.origin)["body"]["originals"] == t.catalogue
    assert (
        order["plan"]["body"]["replay_ns"] == t.values["capacity"]["measurement"]["replay_ns"] + 10
    )
    assert len(order["terms"]) == 2 and all(len(e["universe"]) == 2 for e in order["entries"])
    assert not t.observations and t.archive.lookup("commission/request") is None
    t.active = None
    with pytest.raises(ValueError, match="CONFIRM_REVOKED|MANDATE_REVOKED"):
        owner.advance(wait_until=None, provide=None)
    assert not t.observations


def test_missing_original_and_interrupted_delivery(prepared, monkeypatch):
    t = prepared
    missing = t.raw(t.catalogue)["body"]["originals"]["comparison"]
    partial = replace(t.supplier, originals=lambda k: None if k == missing else t.raw(k))
    assert partial.supply()["body"]["missing"] == ["comparison"]
    assert not list(t.data.root.iterdir())
    writer = s.publish_v1

    def cut(path, value):
        writer(path, value)
        if path.parent == t.data.root:
            raise InterruptedError

    with monkeypatch.context() as patch:
        patch.setattr(s, "publish_v1", cut)
        with pytest.raises(InterruptedError):
            t.supplier.supply()
    [first] = t.data.root.iterdir()
    stat = first.stat()
    receipt = t.publish()
    assert len(list(t.data.root.iterdir())) == 5
    assert t.supplier.supply()["body"] == receipt and stat.st_ino == first.stat().st_ino
    assert not t.observations


def test_each_boundary_and_countersignature(prepared):
    t = prepared
    t.publish()
    with pytest.raises(FileNotFoundError):
        t.deliver("witness")
    with pytest.raises(ValueError, match="JOURNAL_SIGNATURE"):
        t.deliver("reader", lambda _, msg: t.keys["author"].sign(msg).signature.hex())
    for name in m.FIRST:
        first = t.deliver(name)
        assert first == t.deliver(name, lambda *_: pytest.fail("second signature"))
    row = t.sigs.root / (t.expected + "-author.json")
    row.write_bytes(row.read_bytes() + b"x")
    with pytest.raises(ValueError):
        t.deliver("witness")
    assert not t.observations


def test_replay_expiry_generation_and_issuer(prepared):
    t = prepared
    directory = t.directory
    replies = []

    def record(*args):
        replies.append(directory.exchange(*args))
        return replies[-1]

    replace(directory, exchange=record).state(directory.cycle)
    with pytest.raises(ValueError, match="JOURNAL_SIGNATURE"):
        replace(directory, exchange=lambda *_: replies[0]).state(directory.cycle)

    def late(query, deadline):
        value = directory.exchange(query, deadline)
        t.wake(deadline)
        return value

    with pytest.raises(ValueError, match="CONFIRM_TIMEOUT"):
        replace(directory, exchange=late).state(directory.cycle)
    with pytest.raises(ValueError, match="CONFIRM_INDEPENDENCE"):
        replace(directory, generation=2).independent(t.index)
    with pytest.raises(ValueError, match="CONFIRM_INDEPENDENCE"):
        replace(directory, public=t.index["keys"]["author"][0]).independent(t.index)
    t.veto = True
    with pytest.raises(ValueError, match="CONFIRM_VETO"):
        directory.state(directory.cycle)


@pytest.mark.parametrize(
    "reason",
    ["product", "coverage", "units", "scope", "known", "future", "reserve", "sequence", "veto"],
)
def test_invalid_original_even_after_reissue(prepared, reason):
    t = prepared
    first = next(iter(t.source["candidates"].values()))
    cap = t.source["capacity"]
    if reason == "product":
        first["contracts"][0]["instrument"] = "substitute"
    if reason == "coverage":
        first["contracts"].pop()
    if reason == "units":
        t.source["comparison"]["edge"]["unit"] = "USD"
    if reason == "scope":
        cap["samples"][0]["scope"] = s.dg("different")
    if reason == "known":
        cap["samples"].reverse()
    if reason == "future":
        cap["samples"][-1]["known_ns"] += 1
    if reason == "reserve":
        cap["reserve"]["overhead_ns"] = False
    if reason == "sequence":
        t.source["calendar"]["openings"].reverse()
    if reason == "veto":
        t.veto = True
    t.issue()
    with pytest.raises(ValueError, match="SUPPLIER_|INPUT_UNIT"):
        t.supplier.supply()
    assert not t.observations and not list(t.data.root.iterdir())


def rehearsal(t):
    now = duty.now()
    t.source["capacity"]["timing"]["start_ns"] = now + 30 * duty.NS
    for row in t.source["calendar"]["openings"]:
        draft = row["draft"]
        day = row["open_ns"]
        a = day + 3 * s.DAY + s.MIN
        row["window"].update(
            first_close=inputs.q.ctx._iso(a),
            search_at=inputs.q.ctx._iso(a + 380 * s.MIN),
            second_close=inputs.q.ctx._iso(a + 480 * s.MIN),
        )
        draft["preparation"]["freshness"]["xperp_source"] = inputs.q.prep.fresh.BOOK_FIRST
        draft["windows"][str(day)] = dict(
            start=inputs.q.ctx._iso(a - s.DAY), end=inputs.q.ctx._iso(a - s.DAY + 959 * s.MIN)
        )
    t.issue()
    t.owner = t.confirm()
    t.auditor = SigningKey.generate()
    limits = dict(
        cycle=t.archive.cycle,
        generation=1,
        generation_pin=s.dg("external generation"),
        request=t.owner.trusted,
        root=duty.storage._identity(str(t.archive.root.parent)),
        directory=t.directory.public,
        auditor=bytes(t.auditor.verify_key).hex(),
        ready_ns=now,
        start_reserve_ns=10 * duty.NS,
        stop_reserve_ns=s.MIN,
        archive_reserve_ns=s.MIN,
        shutdown_ns=now + 8 * s.DAY,
        calendar_end_ns=now + 9 * s.DAY,
        authority="NONE",
    )
    reach = {}
    for role, secret in t.keys.items():
        key = bytes(secret.verify_key).hex()
        msg = m.trace.message(limits, drill.VERSION, role, key, now)
        reach[role] = {key: dict(at_ns=now, signature=secret.sign(msg).signature.hex())}
    t.target = s.sealed(dict(limits, reachability=reach))
    t.plan = drill.prepare(t.owner, t.target, trusted=t.target["sha256"], directory=t.directory)
    t.pin = t.plan["sha256"]


def test_rehearsal_only_and_reserve(prepared):
    t = prepared
    rehearsal(t)
    design = t.plan["body"]
    assert design["pairs"][0]["shared_minutes"] == 720
    assert (design["archive_seconds"], design["receiver_seconds"]) == (600, 3600)
    assert len(design["scenarios"]) == 18 and design["authority"] == "NONE"
    with pytest.raises(ValueError, match="DRILL_REGISTERED"):
        drill.reopen(t.reopen(), t.plan, trusted=t.pin, programme=s.dg("missing"))
    wrong = deepcopy(t.target["body"])
    wrong["reachability"]["reader"] = wrong["reachability"]["author"]
    with pytest.raises(ValueError, match="DRILL_ENDPOINT"):
        drill.prepare(t.owner, s.sealed(wrong), trusted=s.dg(wrong), directory=t.directory)
    t.wake(duty.now() + 21 * duty.NS)
    with pytest.raises(ValueError, match="DRILL_TIMING"):
        drill.prepare(t.owner, t.target, trusted=t.target["sha256"], directory=t.directory)
    assert not t.observations and not t.archive.lookup("commission/request")


def test_no_false_stop_and_new_controller_reasserts(prepared, monkeypatch):
    t = prepared
    rehearsal(t)
    seen = []
    monkeypatch.setattr(drill.handover.m, "quiescent", lambda: seen.append("check"))
    generation = t.target["body"]["generation_pin"]
    snapshot = drill.supervision.sealed(
        dict(
            schema=drill.supervision.VERSION,
            authority="NONE",
            generation=generation,
            paths=[dict(session=str(i), slot=i) for i in range(1, 6)],
        )
    )
    for running in (True, False, False):
        with ExitStack() as stack:
            children = {
                str(i): stack.enter_context(
                    subprocess.Popen(["/bin/cat"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
                )
                for i in range(1, 6)
            }

            def halt(_):
                seen.append("halt")
                if not running:
                    for child in children.values():
                        child.stdin.close()
                        child.wait(timeout=3)

            controller = drill.handover.GenerationStop(
                generation,
                block_starts=lambda _: seen.append("block"),
                halt=halt,
                verify=lambda _: True,
            )
            witness = drill.supervision.ExitWitness(
                snapshot, trusted=snapshot["sha256"], stop=controller, children=children
            )

            def stop():
                return drill.stop(t.plan, trusted=t.pin, controller=controller, witness=witness)

            if running:
                with pytest.raises(ValueError, match="DRILL_RUNNING"):
                    stop()
                assert all(child.poll() is None for child in children.values())
                assert not controller.confirmed
            else:
                result = stop()["body"]
                assert result["status"] == "STOPPED"
                assert [v["returncode"] for v in result["receipt"]["body"]["exits"]] == [0] * 5
    assert seen == ["block", "halt", "check"] * 3


@pytest.mark.parametrize("cut", drill.CUTS)
def test_reopen_only_the_original_commit(cut):
    stage = drill.CUTS[cut]
    intent, previous, stored = map(s.dg, ("original", "prior", "stored"))
    after = cut.endswith("/after")
    row = dict(stage=stage, intent=intent, parent=previous, commits=[stored] if after else [])

    def resume(other):
        return drill.restart(
            stage,
            intent=intent,
            before=previous,
            read=lambda loc, *_: row if loc == "primary" else other,
        )

    assert resume(deepcopy(row))["commit"] == (stored if after else None)
    for wrong in (
        None,
        dict(row, commits=[stored] * 2),
        dict(row, intent=s.dg("new")),
        dict(row, commits=[] if after else [stored]),
    ):
        with pytest.raises(ValueError, match="DRILL_UNCERTAIN"):
            resume(wrong)


def test_one_event_cannot_approve_its_own_inputs(prepared):
    t = prepared

    def poll():
        return t.supplier.poll(t.directory, t.sigs)

    pending = poll()["body"]
    assert pending["status"] == "AWAITING_INDEPENDENT_INDEX" and not t.active
    t.origin = pending["proposal"]["body"]["index"]
    t.pending = poll()
    assert t.pending["body"]["status"] == "AWAITING_CONFIRMATIONS"
    t.expected = s.dg(t.pending["body"]["case"])
    for role in m.ROLES:
        t.deliver(role)
    assert poll()["body"]["missing"] == ["independent_head"]
    t.active = t.expected
    owner = poll()
    again = replace(t.supplier, originals=lambda *_: pytest.fail("reissued")).poll(
        t.directory, t.sigs
    )
    assert owner.trusted == again.trusted == pending["proposal"]["body"]["request"]
    assert not t.observations and t.archive.lookup("commission/request") is None


def test_separate_audit_requires_all_cases_and_exit_receipts(prepared):
    t = prepared
    rehearsal(t)
    stamp = duty.now()
    t.wake(stamp + 3 * s.MIN)
    digest = s.dg("test")
    signals = {
        "missing_folder": dict(found=False),
        "empty_closure": dict(receipts=[]),
        "lost_heartbeat": dict(expired_ns=stamp),
        "examiner_down": dict(completed=False, intent=digest),
        "late_archive": dict(received_ns=duty.now()),
        "uncertain_delivery": dict(ack=None, resubmitted=False),
        "lost_ack": dict(ack=digest, attempts=[digest, digest], receipts=[digest]),
        "recipient_down": dict(pending=digest, ack=None),
        "veto": dict(veto_ns=stamp, later_starts=[]),
        "still_running": dict(running=[1]),
    }
    records = {}
    generation = t.target["body"]["generation_pin"]

    def store(body):
        packet = s.sealed(deepcopy(body))
        records[packet["sha256"]] = packet
        return packet["sha256"]

    rows = {}
    for name in t.plan["body"]["scenarios"]:
        trial = s.dg(name)
        receipt = drill.supervision.sealed(
            dict(
                schema=drill.supervision.VERSION,
                authority="NONE",
                generation=generation,
                snapshot=trial,
                automatic_followup=False,
                exits=[dict(slot=k, session=str(k), pid=k, returncode=0) for k in range(1, 6)],
            )
        )
        stop = store(
            dict(plan=t.pin, status="STOPPED", authority="NONE", checked_ns=stamp, receipt=receipt)
        )
        row = dict(
            plan=t.pin,
            fault=name,
            authority="NONE",
            generation=generation,
            trial=trial,
            stop=stop,
            known_ns=duty.now(),
            starts_blocked=True,
            submitted=False,
            stop_ns=stamp,
            still_ns=stamp,
            first_stop_confirmed=name != "still_running",
        )
        if name in signals:
            row.update(status=drill.FAULTS[name], observed=signals[name])
        else:
            committed = name.endswith("/after")
            view = dict(
                stage=drill.CUTS[name],
                intent=trial,
                parent=digest,
                commits=[trial] if committed else [],
            )
            row.update(
                intent=trial,
                parent=digest,
                commit=trial if committed else None,
                status="READBACK_ONLY" if committed else "RECHECK_INTENT",
                views=dict(primary=view, independent=deepcopy(view)),
            )
        rows[name] = row

    def audit(data):
        pins = {k: store(v) for k, v in data.items()}
        msg = m.trace.message(t.plan["body"], drill.VERSION, "auditor", pins, duty.now())
        proof = dict(at_ns=duty.now(), signature=t.auditor.sign(msg).signature.hex())
        packet = s.sealed(dict(plan=t.pin, observations=pins, proof=proof, authority="NONE"))
        return drill.audit(
            t.plan,
            trusted=t.pin,
            report=packet,
            expected=packet["sha256"],
            originals=records.get,
            veto=lambda: False,
        )

    assert audit(rows)["body"]["status"] == "REVIEW_ONLY"
    with pytest.raises(ValueError, match="DRILL_REPORT"):
        audit({k: v for k, v in rows.items() if k != "missing_folder"})

    def reject(key, reason, **changes):
        data = deepcopy(rows)
        data[key].update(changes)
        with pytest.raises(ValueError, match=reason):
            audit(data)

    reject("still_running", "DRILL_FIRST_STOP", first_stop_confirmed=True)
    reject("uncertain_delivery", "DRILL_DELIVERY", observed=dict(ack=None, resubmitted=True))
    reject("training/after", "DRILL_RESTART", commit=None)
    reject("booking/before", "DRILL_OBSERVATION", submitted=True)
    reject("lost_ack", "DRILL_OBSERVATION", stop=rows["missing_folder"]["stop"])


def test_unassigned_directory_aborts_before_trust_and_role_veto_blocks_publish(prepared):
    t = prepared
    t.origin = None
    status = t.supplier.poll(t.directory, t.sigs)
    assert status["body"]["status"] == "AWAITING_INDEPENDENT_INDEX"
    assert t.reopen().poll()["body"]["missing"] == ["index"]
    with pytest.raises(ValueError, match="SUPPLIER_VETO"):
        t.supplier.poll(replace(t.directory, veto=lambda: True), t.sigs)
    with pytest.raises(ValueError, match="CUSTODY_OVERLAP"):
        t.supplier.poll(t.directory, t.raw)
    assert t.archive.lookup("commission/mandate") is None


def test_changing_directory_does_not_issue_stale_state(prepared):
    t = prepared
    values = iter([dict(index=t.origin, case=None), dict(index=t.origin, case=s.dg("changed"))])
    query = dict(schema=auth.VERSION, cycle=t.archive.cycle, generation=1, nonce=s.dg(1))
    with pytest.raises(ValueError, match="CONFIRM_CHANGED"):
        auth.answer(query, lookup=lambda *_: next(values), sign=lambda _: "", veto=lambda: False)
    with pytest.raises(ValueError, match="CONFIRM_QUERY"):
        auth.answer(
            dict(query, case=s.dg(2)),
            lookup=lambda *_: pytest.fail("caller supplied digest"),
            sign=None,
            veto=lambda: False,
        )
