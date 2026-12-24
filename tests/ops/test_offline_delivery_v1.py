"""Prospective capacity, role-owned evidence, cold recovery and synthetic study controls."""

import base64
import socket
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import pytest
from scripts.ops.autonomy_control_v1 import (
    machbarkeit as fit,
    signierstelle as office,
    pruefarchiv as archive,
)
from src.experiments.double_play_comparison_lock_v1 import digest, encode, sealed
from src.ops.filegate_recovery_authority_v1 import _signed
from tests.ops import test_offline_collection_chain_v1 as x
from tests.ops import test_double_play_research_v1 as q

NS, REV, wire = x.NS, x.REV, x.service
pytestmark = pytest.mark.usefixtures("n1_path_reservation")


@pytest.fixture
def lab(tmp_path, monkeypatch):
    return x.setup.__wrapped__(tmp_path, monkeypatch, SimpleNamespace())


@pytest.mark.parametrize(
    "change,reason",
    [
        ({"max_sessions": 4}, "REMAINING_LIMIT"),
        ({"network_end_ns": 150000 * NS, "max_sessions": 100}, "NETWORK_WINDOW"),
        ({"train_start_ns": 360000 * NS}, "REFERENCE_WINDOW"),
        ({"network_both": 2}, "NETWORK_WINDOW"),
        ({"network_skip": 1}, "NETWORK_WINDOW"),
        ({"network_loss": 1}, "NETWORK_WINDOW"),
        ({"reference_skip": 1}, "REFERENCE_WINDOW"),
        ({"reference_loss": 1}, "REFERENCE_WINDOW"),
        ({"stable_until_ns": 449999 * NS}, "ASSUMPTIONS"),
        ({"reserve_ns": 50000 * NS}, "REFERENCE_WINDOW"),
        (
            {"network_end_ns": 310000 * NS, "train_start_ns": 320000 * NS, "end_ns": 490000 * NS},
            "REMAINING_LIMIT",
        ),
    ],
)
def test_capacity(lab, change, reason):
    s = lab
    for k, v in change.items():
        dest = s.policy if k in s.policy else s.body if k in s.body else s.policy["planning"]
        dest[k] = v
    s.body["generation"] = digest(s.policy)
    account = dict(
        collection=digest(s.body),
        journal=digest("j"),
        remaining=s.body["max_sessions"],
        authority="NONE",
    )
    with pytest.raises(ValueError, match=reason):
        fit.require_fit(s.policy, s.body, account, REV, s.sources)


@pytest.mark.parametrize("fault", ["limit", "rule", "contract", "policy", "revision"])
def test_before_mandate(lab, fault):
    s = lab
    if fault == "limit":
        s.body["max_sessions"] = 4
    if fault == "rule":
        s.sources["rule"]["fresh_ns"] += 1
    if fault == "contract":
        s.sources["contract"]["currency"] = "EUR"
    if fault == "policy":
        s.sources["request"]["floor"] = "7"
    if fault == "revision":
        s.body["revision"] = "c" * 40
    with pytest.raises(ValueError):
        s.collect()
    assert "COLLECT" not in s.calls and not (s.output / "Auftrag.json").exists()


def copies(s):
    refs = [s.active]
    for checks in s.checks.values():
        for ref in checks.values():
            refs.extend([ref, wire.orders.load(ref)["protocol"]])
    return {r["path"]: base64.b64encode(Path(r["path"]).read_bytes()).decode() for r in refs}


def local_decision(s, role, kind, files, approve=True, **kw):
    name = role + kind
    home = s.base / ("office-" + role)
    home.mkdir(mode=0o700, exist_ok=True)
    local = dict(register=s.register, kind=kind, role=role, authority="NONE", files=files, **kw)
    status = s.lab.save(name + "-status", wire.orders.load(s.active))
    decision = s.lab.save(
        name + "-decision",
        dict(
            role=role,
            register=s.trusted,
            approve=approve,
            status=status,
            expires_ns=190 * NS,
            materials=s.lab.save(name + "-materials", local),
            authority="NONE",
        ),
    )
    return SimpleNamespace(**locals())


def answer(d, packet, sign):
    a, b = socket.socketpair()
    with a, b, ThreadPoolExecutor(1) as pool:
        future = pool.submit(wire.channel(a), packet)
        try:
            office.serve(b, d.role, d.s.trusted, d.decision, d.home, sign)
        finally:
            b.close()
        return future.result()


def test_six_independent_decisions_and_restart(lab):
    s = lab
    files = copies(s)
    proofs = {}
    material = dict(
        journal=x.col.ledger.balance(s.base / "receiver/jobs.sqlite", REV),
        plan=s.policy,
        order=s.body,
        sources=s.sources,
    )
    calls = []

    def ask(role, packet):
        if role not in proofs:
            kind = "PROOF"
            kw = dict(checks=s.checks[role])
        elif len(calls) == 3:
            kind = "REGISTER"
            kw = dict(proofs=proofs)
        else:
            kind = "COLLECT" if role == "mandate" else "COLLECT_REVIEW"
            kw = material
        d = local_decision(s, role, kind, files, **kw)

        def sign(body):
            calls.append(kind)
            return _signed(body, s.lab.keys[role])

        result = answer(d, packet, sign)
        assert answer(d, packet, pytest.fail) == result
        if kind == "PROOF":
            proofs[role] = result
        if kind == "COLLECT":
            material["mandate"] = result
        return result

    for role in s.peers:
        s.peers[role] = lambda packet, r=role: ask(r, packet)
    ref = s.send(s.seed)
    files[ref["path"]] = base64.b64encode(Path(ref["path"]).read_bytes()).decode()
    material["roles"] = ref
    receipt = s.send(dict(s.seed, action="collect", roles=ref, body=s.body, plan=s.policy))
    assert receipt["collection"] == digest(s.body)
    assert calls == ["PROOF"] * 3 + ["REGISTER", "COLLECT", "COLLECT_REVIEW"]


@pytest.mark.parametrize(
    "fault",
    ["refusal", "different", "changed", "withdrawn", "deadline", "outage", "disconnect", "altered"],
)
def test_office_stop(lab, fault):
    s = lab
    role = "producer"
    d = local_decision(
        s, role, "PROOF", copies(s), approve=fault != "refusal", checks=s.checks[role]
    )
    packet = office.expected(d.local, role, s.trusted, 166 * NS)
    if fault == "refusal":
        assert answer(d, packet, pytest.fail) is None
        return
    if fault == "different":
        packet["task"]["body"]["register"] = digest("different")
    if fault == "changed":
        Path(wire.orders.load(d.decision)["materials"]["path"]).write_text("{}")
    if fault == "deadline":
        s.lab.now[0] = 190
    if fault == "withdrawn":
        Path(d.status["path"]).unlink()
    if fault == "disconnect":
        a, b = socket.socketpair()
        a.close()
        with b, pytest.raises(ValueError, match="DISCONNECTED"):
            office.serve(b, role, s.trusted, d.decision, d.home, pytest.fail)
        return

    def sign(body):
        if fault == "outage":
            raise ConnectionError()
        if fault == "altered":
            body.clear()
            return _signed(body, s.lab.keys[role])
        pytest.fail()

    with pytest.raises((ValueError, OSError)):
        answer(d, packet, sign)
    assert not list(d.home.glob("*.signature"))
    if fault == "withdrawn":
        s.lab.save(d.name + "-status", wire.orders.load(s.active))
        with pytest.raises(ValueError, match="INACTIVE"):
            answer(d, packet, pytest.fail)
    if fault == "outage":
        assert (
            answer(d, packet, lambda b: _signed(b, s.lab.keys[role]))["body"]
            == packet["task"]["body"]
        )


def test_frame_limit(monkeypatch):
    monkeypatch.setattr(wire, "LIMIT", 100)
    a, b = socket.socketpair()
    with a, b:
        wire.send(a, "x" * 98)
        assert wire.receive(b) == "x" * 98
        with pytest.raises(ValueError, match="MESSAGE_SIZE"):
            wire.send(a, "x" * 99)
        a.sendall((101).to_bytes(4, "big"))
        with pytest.raises(ValueError, match="MESSAGE_SIZE"):
            wire.receive(b)


def test_cold_restore(lab):
    s = lab
    doc = wire.orders.load(s.collect()["archive"])
    anchor = doc["sha256"]
    for path in doc["body"]["files"]:
        Path(path).unlink()
    s.lab.now[0] = 600000
    out = s.base / "recovered"
    out.mkdir(mode=0o700)
    receipt = archive.restore(doc, anchor, anchor, REV, s.trusted, out)
    assert Path(receipt["path"]).read_bytes() == encode(doc)
    assert archive.restore(doc, anchor, anchor, REV, s.trusted, out) == receipt
    assert not any(Path(path).exists() for path in doc["body"]["files"])


@pytest.mark.parametrize(
    "fault",
    ["policy", "plan", "revision", "role", "missing", "extra", "spent", "register", "anchor"],
)
def test_archive_rechecks(lab, fault):
    s = lab
    doc = wire.orders.load(s.collect()["archive"])
    b = doc["body"]
    if fault == "policy":
        b["sources"]["request"]["floor"] = "7"
    if fault == "plan":
        del b["plan"]
    if fault == "missing":
        b["files"].popitem()
    if fault == "extra":
        b["files"]["unbound"] = ""
    if fault == "spent":
        b["journal"]["spent"] = 1
    if fault == "role":
        b["files"][s.active["path"]] = "e30="
    with pytest.raises((ValueError, KeyError)):
        archive.reopen(
            sealed(b),
            digest("x") if fault == "anchor" else digest(b),
            "c" * 40 if fault == "revision" else REV,
            digest("x") if fault == "register" else s.trusted,
        )


def calendar(program, issued):
    request = program["request"]
    duration = request["economics"]["duration_ns"]
    tick = duration + 2 * NS

    def window(i):
        start = issued + 2 * NS + i * tick
        return dict(
            start_ns=start,
            end_ns=start + duration,
            data=digest(["data", start]),
            groups=[digest(["group", start])],
        )

    n = request["design"]["capacity"]
    request.update(
        issued_ns=issued,
        expiry_ns=issued + (2 * n + 1) * tick,
        windows=[window(2 * i + 1) for i in range(n)],
    )
    program["calendar"] = [dict(shadow=window(2 * i)) for i in range(n)]


def evaluate(program, fixture, tie):
    """Controlled observations, not live forecasts or an issuer admission."""
    _, template, old, rows, _ = deepcopy(fixture)
    models = program["learning"]["models"]
    plan = sealed(dict(template["body"], request=program["request"]))
    items = []
    for row, item, window in zip(
        rows, old["body"]["observations"], program["request"]["windows"], strict=True
    ):
        session = str(window["start_ns"])
        report = digest([session, "paper"])
        row.update(
            session=session,
            report=report,
            models=models["sha256"],
            forecast=digest([session, models["sha256"]]),
        )
        if tie:
            row["observations"] = {
                k: deepcopy(row["observations"]["zero"]) for k in row["observations"]
            }
        items.append(
            sealed(dict(item["body"], plan=plan["sha256"], session=session, report=report))
        )
    panel = sealed(dict(old["body"], plan=plan["sha256"], observations=items))
    result = q.research.selection.select(plan, panel, rows, models, True)
    outcome = q.research.conclude(
        program, plan, panel, rows, panel["body"]["next_step"], result, True
    )["body"]
    assert outcome["productive_apply_authorized"] is False
    return result, outcome


@pytest.mark.parametrize("scenario", ["pending", "replicate", "tie"])
def test_signed_order_through_independent_repeat(tmp_path, monkeypatch, scenario, capsys):
    import json
    import sys

    example = x.neural.lab.__wrapped__(tmp_path.resolve(), monkeypatch)
    trial = example.build()
    fixture = q.selection_fixture()
    p = deepcopy(trial.p)
    del p["learning"]
    p["request"] = deepcopy(fixture[1]["body"]["request"])
    calendar(p, 500000 * NS)

    def configure(policy, sources):
        req = p["request"]
        terms = sources["contract"]
        req.update(
            contract=digest(terms), instrument=terms["instrument"], currency=terms["currency"]
        )
        req["economics"]["contract"] = digest(terms)
        rule = dict(
            trial.rule, contract=digest(terms), revision=REV, through_ns=3 * req["expiry_ns"]
        )
        sources.update(request=deepcopy(req), rule=rule)
        policy.update(policy=q.research.policy_id(req))
        policy["planning"]["rule"] = digest(rule)

    s = x.setup.__wrapped__(tmp_path, monkeypatch, SimpleNamespace(configure=configure))
    receipt = s.collect()
    key = receipt["collection"]
    base = wire.orders.load(receipt["archive"])
    anchor = base["sha256"]
    assert archive.reopen(base, anchor, REV, s.trusted)["order"] == key
    terms, meta, rule = (s.sources[k] for k in ("contract", "metadata", "rule"))
    rows, reports, batches = {}, {}, []
    for i in range(5):
        t = fit.daily_offset() // NS + 86400 * i
        (episode,) = x.neural.examples(t + 2, 80 + i, [0.2])
        for source in episode["sources"]:
            source["deadline"] = t + 20000
        for packet in episode["packets"]:
            packet.update(
                funding_deadline=t + 20000,
                instrument=terms["instrument"],
                currency=terms["currency"],
            )
        name = episode["packets"][0]["session"]
        rows[name] = dict(
            order=key, instrument=s.pair, created=t, state="RETURNED", selection=digest(name)
        )
        reports[name] = dict(group=episode["group"], created=t, completed=t + fit.DURATION)
        batches.append(dict(episode, session=name))
    report = dict(
        revision=REV,
        cutoff_ns=s.body["end_ns"],
        orders={key: s.body},
        head=key,
        rows=rows,
        revoked=[],
        groups=[dict(**s.pair, sessions=list(rows))],
        spent=5,
        exclusions={},
        blocked={},
        authority="NONE",
        training=[
            dict(**s.pair, profile=digest(meta), metadata=meta, batches=batches, reports=reports)
        ],
    )
    if scenario == "pending":
        name = batches.pop()["session"]
        report["exclusions"][name] = dict(status="PENDING")
        with pytest.raises(ValueError, match="PENDING"):
            x.plan.split(report, s.policy, key, terms)
        return
    split = x.plan.split(report, s.policy, key, terms)
    original = batches[-2:]
    p["train"].update(
        start_ns=s.policy["train_start_ns"],
        end_ns=451000 * NS,
        groups=[b["group"] for b in original],
    )
    p["validation"].update(start_ns=480000 * NS, end_ns=490000 * NS)
    dev = p["development"]["body"]
    spec = dev["spec"]
    spec.update(
        contract=terms,
        trained_ns=report["cutoff_ns"],
        windows={"1": example.win(452000, 462000), "2": example.win(465000, 475000)},
    )
    spec["pair"]["revision"] = REV
    prior = sealed(dict(example.prior["body"], pair=digest(spec["pair"])))
    dev["completed"]["2"]["result"] = prior["sha256"]
    p.update(development=sealed(dev), rule=digest(rule))
    p["originals"]["paper"] = x.neural.frame.prepare(
        p, x.plan.dev.episodes(original), meta, prior, delay_ms=1
    )
    approval = dict(
        collection=dict(
            plan=s.policy,
            order=key,
            inventory=digest(report),
            models=split["learning"]["models"]["sha256"],
        )
    )
    payload = dict(
        metadata=meta,
        basis=dict(approval=approval),
        request=sealed(spec),
        train=p["train"],
        validation=p["validation"],
        embargo_ns=NS,
        originals=original,
    )
    with monkeypatch.context() as mp:
        mp.setattr(x.col, "report", lambda *a: deepcopy(report))
        comparison = x.plan.comparison(payload, p, rule)
        # The confirmed export is synthetic. Read it through the public comparison command.
        series = SimpleNamespace(
            audit=lambda: dict(head=digest("head"), program=p),
            snapshot=lambda: (
                {"OPEN": {"event": {"body": {"payload": payload}}}},
                digest("head"),
                True,
            ),
        )
        mp.setattr(x.roles.host, "approved", lambda *a, **kw: series)
        mp.setattr(x.col.ctl, "command", lambda *a: REV if a[-1] == "HEAD" else "")
        seed = s.lab.save(
            "comparison",
            dict(
                release={},
                program=s.lab.save("program", p),
                rule=s.lab.save("rule", rule),
                archive=dict(file=receipt["archive"], anchor=anchor, register=s.trusted),
            ),
        )
        mp.setattr(sys, "argv", ["test", "comparison", seed["path"], seed["digest"]])
        wire.orders.main()
        bundle = json.loads(capsys.readouterr().out)
    out = s.base / "recovered"
    out.mkdir(mode=0o700)
    for path in base["body"]["files"]:
        Path(path).unlink()
    restored = archive.restore(bundle, bundle["sha256"], anchor, REV, s.trusted, out)
    cold = office.packet(Path(restored["path"]))
    recovered = archive.replay(cold, bundle["sha256"], anchor, REV, s.trusted)
    assert recovered == comparison and recovered["body"]["program"] == digest(p)
    assert not recovered["body"]["training_allowed"]
    bad = deepcopy(cold["body"])
    bad["payload"]["originals"].pop()
    with pytest.raises(ValueError, match="SPLIT"):
        archive.replay(sealed(bad), digest(bad), anchor, REV, s.trusted)
    first = dict(cold["body"]["program"], learning=recovered["body"]["learning"])
    result, outcome = evaluate(first, fixture, scenario == "tie")
    if scenario == "tie":
        assert outcome["disposition"] == "REPLAN" and not outcome["winners"]
        assert any(c["cause"] == "NO_MODEL_WINNER" for c in outcome["causes"])
        return
    assert outcome["disposition"] == "REPLICATE"
    second = deepcopy(first)
    issued = first["request"]["expiry_ns"] + 10 * NS
    calendar(second, issued)
    second["learning"]["predecessor"] = q.research.selection.proposal(
        digest(first), digest(outcome), issued - NS, result
    )
    assert q.research.fresh(first, second)
    assert q.research.policy_id(second["request"]) == s.policy["policy"]
    _, repeat = evaluate(second, fixture, False)
    assert repeat["disposition"] == "REPLICATED" and repeat["winners"] == outcome["winners"]
    second["calendar"][0]["shadow"]["data"] = first["request"]["windows"][0]["data"]
    with pytest.raises(ValueError, match="REUSE"):
        q.research.fresh(first, second)


def test_office_checks_signed_development_copies(tmp_path, monkeypatch):
    s = x.setup.__wrapped__(tmp_path, monkeypatch, SimpleNamespace(param="DEVELOP"))
    seq = x.roles.series.sequence.__wrapped__()
    case = x.roles.series.lab.__wrapped__(s.base, seq, monkeypatch)
    case.roles.update(s.lab.keys)
    case.cfg["keys"] = s.lab.public
    monkeypatch.setattr(wire.record, "time_ns", lambda: case.now[0] * NS)
    monkeypatch.setattr(wire.orders, "time_ns", lambda: case.now[0] * NS)
    seq[0]["basis"] = dict(approval=dict(collection={}))
    # Exercise role handoffs, the independent OPEN checks have dedicated intake tests.
    monkeypatch.setattr(wire.orders, "verify_open", lambda *a: None)
    monkeypatch.setattr(wire.orders, "verify_command", lambda *a: None)
    case.cfg["identity"] = digest(dict(roles=s.trusted, payload=digest(seq[0])))
    ref = s.send(s.seed)
    files = copies(s)
    files[ref["path"]] = base64.b64encode(Path(ref["path"]).read_bytes()).decode()
    local = dict(
        manifest=case.cfg,
        roles=ref,
        files=files,
        register=s.register,
        authority="NONE",
        confirmations={},
    )
    release = dict(paper_only=True, development=dict(s.lab.save("manifest", case.cfg), roles=ref))
    req = dict(s.seed, action="advance", release=release)

    def ask(role, packet):
        local.update(rows=case.open().snapshot()[0], role=role)
        assert encode(office.expected(local, role, s.trusted, case.now[0] * NS)) == encode(packet)
        return _signed(packet["task"]["body"], s.lab.keys[role])

    for role in s.peers:
        s.peers[role] = lambda packet, r=role: ask(r, packet)
    for i, payload in enumerate(seq):
        event = case.event(i, payload)
        action = office.FLOW[i]
        if action in office.ROLES:
            local.update(kind=action, command=event["body"])
            assert not s.send(dict(req, command=event["body"]))["confirmed"]
        else:
            case.open().advance(event, gate=lambda: None, select=True)
        local.update(kind="CONFIRM")
        assert s.send(req)["confirmed"]
        local["confirmations"][action] = office.packet(
            case.open().control / f"{i:02d}-{action}.json"
        )
    del local["confirmations"][office.FLOW[0]]
    with pytest.raises(ValueError, match="CONFIRMATIONS"):
        office.expected(local, "reviewer", s.trusted, case.now[0] * NS)


def test_calendar_exact_boundaries_and_budget(lab):
    s = lab
    offset = fit.daily_offset()
    runtime = fit.DURATION * NS + s.policy["planning"]["delay_ns"]
    s.policy["network_end_ns"] = offset + 2 * fit.DAY + runtime
    s.body["start_ns"] = offset
    s.body["end_ns"] = offset + 4 * fit.DAY + runtime + s.body["reserve_ns"]

    def evaluate_fit(remaining):
        s.body["generation"] = digest(s.policy)
        account = dict(
            collection=digest(s.body), journal=digest("j"), remaining=remaining, authority="NONE"
        )
        return fit.forecast(s.policy, s.body, account, REV)

    assert evaluate_fit(5)["reasons"] == ["REFERENCE_WINDOW"]
    s.body["end_ns"] += 1
    assert evaluate_fit(5)["reasons"] == []
    limited = evaluate_fit(4)
    assert limited["collection_capacity"] == 4 and not limited["comparison_possible"]
    assert limited["reasons"] == ["REMAINING_LIMIT"]
    s.policy["network_end_ns"] -= 1
    assert evaluate_fit(5)["reasons"] == ["NETWORK_WINDOW"]
