"""Finite local handoffs and synthetic histories. No host starts or persistent keys."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
import socket
import pytest
from scripts.ops.autonomy_control_v1 import (
    rollendienst as service,
    trainingsplan as plan,
    trainingsoriginale as ex,
    erhebung as col,
)
from scripts.ops.scheduled_test_slots_v1.journal import Journal
from src.experiments.double_play_comparison_lock_v1 import digest, encode
from src.ops.filegate_recovery_authority_v1 import _signed
from tests.ops import (
    test_collection_series_v2 as sessions,
    test_rollenakte_v1 as roles,
    test_offline_neural_paper_v1 as neural,
)

pytestmark = pytest.mark.usefixtures("n1_path_reservation")
NS = 10**9
REV = roles.intake.REV


@pytest.fixture
def setup(tmp_path, monkeypatch, request):
    purpose = getattr(request, "param", "COLLECT")
    base = tmp_path.resolve()
    lab = roles.lab.__wrapped__(base, monkeypatch)
    monkeypatch.setattr(col.ctl, "receiver", base)
    Journal(base / "receiver").initialize(3600)
    output = base / "out"
    output.mkdir(mode=0o700)
    pair = sessions.pair("TEST")
    meta = dict(neural.pair.CONTRACT.to_dict(), symbol=pair["native"], quote_currency="USDT")
    terms = dict(
        instrument=meta["symbol"],
        currency=meta["quote_currency"],
        spec=digest(meta),
        taker=neural.pair.COSTS["taker"],
    )
    criteria = dict(
        contract=digest(terms),
        instrument=terms["instrument"],
        currency=terms["currency"],
        risk_policy=digest("risk"),
        regimes=["early"],
        floor="0",
        coverage="1",
        stress_floor="0",
        max_loss="1",
        embargo_ns=NS,
        design=dict(variants=2),
        economics=dict(duration_ns=NS, min_span_ns=NS, candidate="1", delta="1"),
    )
    rule = dict(contract=digest(terms), revision=REV, fresh_ns=2 * NS)
    sources = dict(metadata=meta, contract=terms, request=criteria, rule=rule)
    policy = dict(
        revision=REV,
        instance=digest("instance"),
        instrument=pair,
        metadata=digest(meta),
        contract=digest(terms),
        policy=plan.research.policy_id(criteria),
        planning=dict(
            network_both=3,
            network_loss=0,
            network_skip=0,
            reference_loss=0,
            reference_skip=0,
            delay_ns=300 * NS,
            stable_until_ns=500000 * NS,
            rule=digest(rule),
        ),
        network_end_ns=250000 * NS,
        train_start_ns=260000 * NS,
        embargo_ns=NS,
        authority="NONE",
    )
    if hasattr(request, "configure"):
        request.configure(policy, sources)
    generation = digest(policy)
    active = lab.save("live-test", dict(status="ACTIVE", generation=generation))
    register = dict(
        keys=lab.public,
        custodians={r: "Service " + r for r in lab.public},
        purpose=purpose,
        revision=REV,
        start_ns=NS,
        expires_ns=(500000 if purpose == "COLLECT" else 20000) * NS,
        active=active,
    )
    trusted = digest(register)
    checks = {}
    for role, key in lab.public.items():
        checks[role] = {}
        for name in service.orders.CHECKS:
            entry = dict(
                role=role,
                key=key,
                check=name,
                revision=REV,
                purpose=purpose,
                generation=generation,
            )
            protocol = lab.save(
                role + name + "log",
                dict(**entry, observed_ns=12 * NS, source="fixture", result=name),
            )
            checks[role][name] = lab.save(
                role + name, dict(**entry, passed=True, protocol=protocol)
            )
    permission = lab.save(
        "permit", dict(scope="OFFLINE_REVIEW", register=trusted, authority="NONE")
    )
    seed = dict(
        folders=lab.folders,
        output=str(output),
        register=register,
        permission=permission,
        action="enroll",
        checks=checks,
        sources=sources,
    )
    body = dict(
        revision=REV,
        identity=trusted,
        generation=generation,
        instruments=[pair],
        authority="NONE",
        start_ns=200 * NS,
        end_ns=450000 * NS,
        reserve_ns=NS,
        max_sessions=5,
        previous=None,
    )
    calls = []

    def exchange(role, packet):
        task = packet["task"]
        assert task["role"] == role and packet["register"] == register
        calls.append(task["kind"])
        if task["kind"] == "REGISTER":
            assert len(packet["support"]["proofs"]) == 3
            assert sum(map(len, packet["support"]["originals"].values())) == 18
        if task["kind"] == "COLLECT_REVIEW":
            assert packet["support"]["mandate"]["body"] == body
        with ThreadPoolExecutor(1) as pool:
            client, peer = socket.socketpair()
            with client, peer:
                result = pool.submit(
                    service.serve_one,
                    peer,
                    role,
                    trusted,
                    expected=lambda: digest(packet),
                    approve=lambda q: q == packet,
                    sign=lambda b: _signed(b, lab.keys[role]),
                )
                answer = service.channel(client)(packet)
                result.result()
                return answer

    peers = {k: lambda p, k=k: exchange(k, p) for k in lab.public}

    def send(data):
        return service.process(data, REV, trusted, peers)

    def collect():
        return send(dict(seed, action="collect", roles=send(seed), body=body, plan=policy))

    return roles.intake.SimpleNamespace(**locals())


def test_signed_collection_restart_and_read_only_journal(setup):
    s = setup
    db = s.base / "receiver/jobs.sqlite"
    raw = db.read_bytes()
    receipt = s.collect()
    assert s.collect() == receipt
    assert s.calls == ["PROOF"] * 3 + ["REGISTER", "COLLECT", "COLLECT_REVIEW"]
    release = service.orders.load(receipt["input"])
    assert col.manifest(release, REV, [2]).key == receipt["collection"] == digest(s.body)
    assert receipt["remaining"] == 5 and receipt["authority"] == "NONE"
    assert db.read_bytes() == raw


@pytest.mark.parametrize(
    "fault",
    [
        "changed_log",
        "foreign",
        "denied",
        "status",
        "permission",
        "plan",
        "previous",
        "time",
        "late",
    ],
)
def test_failed_handoff(setup, fault):
    s = setup
    if fault == "changed_log":
        Path(service.orders.load(s.checks["producer"]["renew"])["protocol"]["path"]).write_text(
            "{}"
        )
    if fault == "foreign":
        s.peers["reviewer"] = lambda packet: _signed(packet["task"]["body"], s.lab.keys["producer"])
    if fault == "denied":
        s.peers["producer"] = lambda packet: None
    if fault == "status":

        def withdraw(packet):
            response = s.exchange("mandate", packet)
            Path(s.active["path"]).unlink()
            return response

        s.peers["mandate"] = withdraw
    if fault == "permission":
        Path(s.permission["path"]).unlink()
    if fault == "plan":
        s.policy["policy"] = digest("different")
    if fault == "previous":
        s.body["previous"] = digest("prior")
    if fault == "late":
        s.lab.now[0] = 200
    if fault == "time":
        s.lab.now[0] = 500001
    with pytest.raises((ValueError, FileNotFoundError)):
        s.collect()
    assert not (s.output / "Pruefeingang.json").exists()


def test_denial_and_independently_pinned_copy(setup):
    s = setup
    seen = []

    def refuse(p):
        for bad in (True, False):
            a, b = socket.socketpair()
            with a, b:
                msg = dict(packet=p, nonce=digest(1))
                service.send(a, msg)

                def worker():
                    service.serve_one(
                        b,
                        "mandate",
                        s.trusted,
                        expected=lambda: digest("wrong" if bad else p),
                        approve=lambda _: False,
                        sign=seen.append,
                    )

                if bad:
                    with pytest.raises(ValueError, match="INDEPENDENT_COPY"):
                        worker()
                else:
                    worker()
                    assert service.receive(a) == dict(request=digest(msg), reply=None)
        return None

    s.peers["mandate"] = refuse
    with pytest.raises(ValueError, match="REFUSED"):
        s.collect()
    assert not seen


def test_balance_and_pending(tmp_path, monkeypatch):
    s = sessions.series.__wrapped__(tmp_path, monkeypatch)
    assert s.trial(1, 180, "OTHER") is None
    assert s.trial(2, 86580) == "RETURNED"
    ledger = col.ledger.balance(s.journal.db, REV)
    assert [v["state"] for v in ledger["rows"].values()] == ["SKIPPED", "RETURNED"]
    result = col.report(REV, 86581 * NS)
    assert result["exclusions"] == {"scheduled-2-s2": dict(status="PENDING", samples=0)}
    assert result["training"] == []


def test_no_turn_replay_and_missing_expected_model(tmp_path, monkeypatch):
    t = ex.turn
    root = tmp_path.resolve()
    monkeypatch.setattr(col.ctl, "learning", root)
    name = "scheduled-83-s2"
    source = dict(
        session=name,
        slot=2,
        scope=dict(implementation=REV),
        rows=[],
        created=10,
        attempt=1,
        instrument="CAN",
        native="TEST",
        admission=digest(3),
    )
    doc = dict(batch=source, frozen_at=100)
    folder = root / name
    folder.mkdir()
    path = folder / t.NAME
    binding = t._binding_path(root, name)
    binding.parent.mkdir()

    def write(path, value):
        path.write_bytes(t.bridge.packets._bytes(dict(body=value, sha256=t.digest_v1(value))))

    write(path, doc)
    write(binding, t._binding(doc, None, None))
    monkeypatch.setattr(
        t.bridge, "verify_receipt", lambda *a, completion: completion.update(economics={})
    )
    monkeypatch.setattr(t, "_batch", lambda *a: source)
    monkeypatch.setattr(t, "_record", lambda *a: doc)
    inv = dict(groups=[dict(canonical="CAN", native="TEST", sessions=[name])])
    excluded = {}

    def read():
        return list(col.training(inv, REV, service.record.time_ns(), exclusions=excluded))

    assert read() == [] and excluded[name]["status"] == "NO_TURN"
    write(binding, t._binding(doc, None, dict(expected=True)))
    with pytest.raises(ValueError, match="TURN_MODEL_MISSING"):
        read()
    binding.unlink()
    with pytest.raises(ValueError, match="INCOMPLETE_PUBLICATION"):
        read()


@pytest.fixture
def study(tmp_path, monkeypatch):
    example = neural.lab.__wrapped__(tmp_path.resolve(), monkeypatch)
    trial = example.build()
    p = trial.p
    spec = p["development"]["body"]["spec"]
    pair = dict(canonical="CAN", native=example.spec["symbol"])
    layout = dict(
        revision=trial.revision,
        instance=digest("one"),
        instrument=pair,
        metadata=digest(example.spec),
        contract=digest(example.contract),
        policy=plan.research.policy_id(p["request"]),
        network_end_ns=1900 * NS,
        train_start_ns=2000 * NS,
        embargo_ns=NS,
        authority="NONE",
    )
    cfg = dict(
        generation=digest(layout),
        revision=trial.revision,
        instruments=[pair],
        start_ns=NS,
        end_ns=2599 * NS,
        authority="NONE",
    )
    key = digest(cfg)
    rows = {}
    reports = {}
    batches = []
    for item in deepcopy(example.history + example.ref):
        name = item["packets"][0]["session"]
        start = int(item["packets"][0]["observed"]) - 1
        rows[name] = dict(order=key, instrument=pair, created=start, state="RETURNED")
        reports[name] = dict(group=item["group"], created=start, completed=start + 180)
        batches.append(dict(item, session=name))
    report = dict(
        revision=trial.revision,
        cutoff_ns=2600 * NS,
        orders={key: cfg},
        head=key,
        rows=rows,
        revoked=[],
        groups=[dict(**pair, sessions=list(rows))],
        exclusions={},
        training=[
            dict(
                **pair,
                profile=digest(example.spec),
                metadata=example.spec,
                batches=batches,
                reports=reports,
            )
        ],
    )
    monkeypatch.setattr(col, "report", lambda *a: deepcopy(report))

    def split():
        return plan.split(deepcopy(report), layout, key, example.contract)

    approval = dict(
        collection=dict(
            plan=layout, order=key, inventory=digest(report), models=example.models["sha256"]
        )
    )
    payload = dict(
        metadata=example.spec,
        basis=dict(approval=approval),
        request=dict(body=spec),
        train=p["train"],
        validation=p["validation"],
        embargo_ns=NS,
        originals=deepcopy(batches[-2:]),
    )
    return roles.intake.SimpleNamespace(**locals())


def test_complete_model_handoff(study):
    s = study
    result = s.split()
    assert result["coverage"] == dict(
        network=dict(LONG=6, SHORT=6), reference=dict(LONG=2, SHORT=2)
    )
    assert result["learning"] == s.p["learning"]
    draft = deepcopy(s.p)
    del draft["learning"]
    receipt = plan.comparison(s.payload, draft, s.trial.rule)["body"]
    assert (
        receipt["learning"] == result["learning"]
        and receipt["productive_apply_authorized"] is False
    )
    with pytest.raises(ValueError, match="POLICY"):
        plan.comparison(s.payload, draft, dict(s.trial.rule, through_ns=1))
    draft["request"]["floor"] = "7"
    with pytest.raises(ValueError, match="POLICY"):
        plan.comparison(s.payload, draft, s.trial.rule)


@pytest.mark.parametrize(
    "fault",
    [
        "revoked",
        "short",
        "journal",
        "changed",
        "training",
        "order",
        "late",
        "pending",
        "missing",
        "profile",
        "reuse",
    ],
)
def test_split_stops(study, fault):
    s = study
    name = s.batches[0]["session"]
    if fault == "revoked":
        s.report["revoked"].append(s.cfg["generation"])
    if fault == "short":
        for row in s.batches[:5]:
            row["targets"][-1]["window_status"] = "LATE"
    if fault == "journal":
        s.report["rows"][name]["created"] += 1
    if fault == "changed":
        s.layout["network_end_ns"] -= 1
    if fault == "training":
        s.payload["originals"].pop()
        with pytest.raises(ValueError, match="SPLIT"):
            plan.verify(s.payload, s.spec)
        return
    if fault == "order":
        s.report["head"] = digest("next")
    if fault == "late":
        s.report["cutoff_ns"] = 2499 * NS
    if fault == "pending":
        s.batches.pop(0)
        s.report["exclusions"][name] = dict(status="PENDING")
    if fault == "missing":
        s.batches.pop()
    if fault == "profile":
        s.report["training"][0]["profile"] = digest("changed")
    if fault == "reuse":
        s.batches[0]["group"] = s.batches[-1]["group"]
    with pytest.raises(ValueError):
        s.split()


def test_exclusion_ledger_and_inventory_anchor(study):
    s = study
    name = s.batches.pop(0)["session"]
    s.report["exclusions"][name] = dict(status="NO_TURN", created=s.rows[name]["created"])
    assert s.split()["excluded"] == {name: "NO_TURN"}
    with pytest.raises(ValueError, match="INVENTORY_CHANGED"):
        plan.verify(s.payload, s.spec)


def test_mixed_account_never_exports_damaged_group(tmp_path, monkeypatch):
    s = sessions.series.__wrapped__(tmp_path, monkeypatch)
    assert s.trial(1, 180) == "RETURNED"
    assert s.trial(2, 86580) == "RETURNED"
    name = "scheduled-1-s2"
    root = col.ctl.learning / name
    root.mkdir(parents=True)
    (root / ex.turn.NAME).write_text("{}")
    report = col.report(REV, 86581 * NS, diagnose=True)
    assert report["blocked"] == {name: "DEVELOPMENT_INCOMPLETE_PUBLICATION"}
    assert (
        report["training"] == [] and report["exclusions"]["scheduled-2-s2"]["status"] == "PENDING"
    )
    with pytest.raises(ValueError, match="INCOMPLETE_PUBLICATION"):
        col.report(REV, 86581 * NS)


def test_wrong_release_after_delivery(setup):
    s = setup

    def change(packet):
        response = s.exchange("reviewer", packet)
        if packet["task"]["kind"] == "COLLECT_REVIEW":
            Path(s.permission["path"]).unlink()
        return response

    s.peers["reviewer"] = change
    with pytest.raises(FileNotFoundError):
        s.collect()
    assert not (s.output / "Auftrag.json").exists()


def test_gate_rechecks_journal_after_signature(setup, monkeypatch):
    s = setup

    def change(packet):
        answer = s.exchange("mandate", packet)
        if packet["task"]["kind"] == "COLLECT":
            prev = col.ledger.preflight
            monkeypatch.setattr(
                col.ledger, "preflight", lambda *a: dict(prev(*a), journal=digest("later"))
            )
        return answer

    s.peers["mandate"] = change
    with pytest.raises(ValueError, match="STALE"):
        s.collect()
    assert not (s.output / "Pruefeingang.json").exists()


@pytest.mark.parametrize("setup", ["DEVELOP"], indirect=True)
def test_development_delivery_through_all_nine_states(setup, monkeypatch):
    s = setup
    seq = roles.series.sequence.__wrapped__()
    case = roles.series.lab.__wrapped__(s.base, seq, monkeypatch)
    case.roles.update(s.lab.keys)
    case.cfg["keys"] = s.lab.public
    monkeypatch.setattr(service.record, "time_ns", lambda: case.now[0] * NS)
    monkeypatch.setattr(service.orders, "time_ns", lambda: case.now[0] * NS)
    # Isolate transport from the original-data intake and stub only the OPEN checks.
    seq[0]["basis"] = dict(approval=dict(collection={}))
    monkeypatch.setattr(service.orders, "verify_open", lambda *a: None)
    monkeypatch.setattr(service.orders, "verify_command", lambda *a: None)
    case.cfg["identity"] = digest(dict(roles=s.trusted, payload=digest(seq[0])))
    roles_ref = s.send(s.seed)
    release = dict(
        paper_only=True, development=dict(s.lab.save("manifest", case.cfg), roles=roles_ref)
    )
    req = dict(s.seed, action="advance", release=release)
    for i, payload in enumerate(seq):
        event = case.event(i, payload)
        if i in (2, 6):
            assert s.send(req)["wait"] == service.record.FLOW[i]
            case.open().advance(event, gate=lambda: None, select=True)
        else:
            assert not s.send(dict(req, command=event["body"]))["confirmed"]
        ack = s.send(req)
        assert ack["confirmed"] and len(ack["steps"]) == i + 1
    assert s.send(req)["head"] == case.open().audit()["head"]
    assert s.calls.count("CONFIRM") == 9 and len(s.calls) == 20


def test_protocol_rechecked_by_receiver(setup):
    s = setup
    release = service.orders.load(s.collect()["input"])
    Path(service.orders.load(s.checks["reviewer"]["restart"])["protocol"]["path"]).unlink()
    with pytest.raises(FileNotFoundError):
        col.manifest(release, REV, [2])


@pytest.mark.parametrize("setup", ["DEVELOP"], indirect=True)
def test_original_split_to_signed_open_and_control_copy(setup, study, monkeypatch):
    """The source files and clock are fixtures. Real split, OPEN checks, transport and confirmation."""
    import json

    s = setup
    data = study
    orders = service.orders
    s.lab.now[0] = 2700
    monkeypatch.setattr(service.record.records, "time_ns", lambda: s.lab.now[0] * NS)
    for name in ("control", "records"):
        (s.base / name).mkdir(mode=0o700)
    original = roles.series.sequence.__wrapped__()[0]
    spec = original["request"]["body"]
    spec["windows"]["1"].update(start_ns=3000 * NS, end_ns=10300 * NS)
    spec["windows"]["2"].update(start_ns=10500 * NS, end_ns=18000 * NS)
    spec["terms"].update(funding_due=11000, end=17500)
    original["validation"].update(start_ns=18100 * NS, end_ns=18300 * NS)
    for k in original["train"]["groups"]:
        del original["groups"][k]
    original["train"].update(start_ns=2000 * NS, end_ns=2600 * NS)
    model = dict(method="test", version=1, source=digest("model"), known_ns=NS)
    question = spec["pair"]["question"]
    arms = {
        r: dict(
            experiment_id=v["experiment"],
            parameters=dict(
                question=question, policy=json.loads(orders.dev.study.lock.policy_bytes(r))
            ),
        )
        for r, v in spec["pair"]["arms"].items()
    }
    data.layout.update(revision=REV, contract=digest(spec["contract"]))
    data.cfg.update(revision=REV, generation=digest(data.layout))
    key = digest(data.cfg)
    data.report.update(head=key, orders={key: data.cfg}, revision=REV)
    for row in data.rows.values():
        row["order"] = key
    ref = s.send(s.seed)
    seed = dict(
        roles=ref,
        canonical="CAN",
        control=str(s.base / "control"),
        records=str(s.base / "records"),
        open_expires_ns=2850 * NS,
        expires_ns=19000 * NS,
        reserve_ns=NS,
        version=spec["pair"]["compatibility"]["version"],
        model=model,
        arms=arms,
        terms=spec["terms"],
        windows=spec["windows"],
        trained_ns=2600 * NS,
        registered_ns=2660 * NS,
        policies={
            k: spec["contract"][k]
            for k in ("risk_policy", "portfolio", "selector", "rotation", "risk_budget")
        },
        approval=dict(
            question=question,
            model=digest(model),
            instrument="TEST",
            purpose="DEVELOP",
            authority="NONE",
            revision=REV,
        ),
        collection_plan=data.layout,
        collection_order=key,
        **{
            k: original[k]
            for k in (
                "metadata",
                "judgment",
                "trace",
                "embargo_ns",
                "groups",
                "train",
                "validation",
            )
        },
    )

    def collect(names, *args):
        return [deepcopy(b) for b in data.batches if b["session"] in names], {
            n: data.reports[n] for n in names
        }

    monkeypatch.setattr(ex, "collect", collect)
    with pytest.raises(ValueError, match="COLLECTION_SPLIT"):
        orders.prepare(dict(seed, sessions=[data.batches[-1]["session"]]), REV)
    draft = orders.prepare(seed, REV)["body"]
    release = dict(
        paper_only=True, development=dict(s.lab.save("manifest", draft["manifest"]), roles=ref)
    )
    req = dict(s.seed, action="advance", release=release)
    first = dict(req, command=draft["command"])
    data.report["spent"] = 10
    with pytest.raises(ValueError, match="INVENTORY_CHANGED"):
        s.send(first)
    del data.report["spent"]
    assert s.send(first)["confirmed"] is False
    assert s.send(req)["confirmed"]
    assert s.calls[-2:] == ["OPEN", "CONFIRM"]


def test_mixed_report_keeps_earlier_model_pinned(tmp_path, monkeypatch):
    from dataclasses import replace

    root = tmp_path.resolve()
    name, pending, empty, damaged = [f"scheduled-{i}-s2" for i in range(80, 84)]
    group = dict(canonical="CAN", native="TEST", sessions=[name, pending, empty])
    monkeypatch.setattr(col.ctl, "learning", root)
    monkeypatch.setattr(col.ledger, "balance", lambda *a: dict(groups=[group]))
    meta = dict(symbol="TEST", quote_currency="USD")
    points, proof = roles.intake.history(10, 1)
    points[1] = replace(points[1], episode="next")
    record = dict(
        batch=dict(
            created=1,
            completed=90,
            attempt=1,
            instrument="CAN",
            native="TEST",
            projection=digest(name),
            admission=digest("admitted"),
            rows=ex.turn.research.measure(points)[:1],
        )
    )
    model = dict(
        session=name, contract=dict(revision=REV, contract=meta), study=ex.turn.digest_v1(record)
    )
    folder = root / name
    folder.mkdir()

    def publish(path, body):
        col.ctl.dump(path, dict(body=body, sha256=ex.turn.digest_v1(body)))

    publish(folder / ex.turn.NAME, record)
    publish(folder / ex.turn.turn.MODEL, model)
    saved = ex.turn.bridge.file_snapshot(list(folder.iterdir()))
    monkeypatch.setattr(ex.turn, "model_snapshot", lambda *a: dict(saved))
    monkeypatch.setattr(
        ex.turn.bridge, "_projection", lambda *a: dict(content_digest=digest(name), packet={})
    )
    monkeypatch.setattr(ex.turn, "capture", lambda *a: points)
    monkeypatch.setattr(ex, "proofs", lambda *a: proof)
    original = ex.no_model
    change = False

    def missing(session, *args):
        if session == empty:
            if change:
                publish(folder / ex.turn.NAME, record)
            return dict(status="NO_TURN", samples=0), {root / empty / ex.turn.turn.MODEL: None}
        return original(session, *args)

    monkeypatch.setattr(ex, "no_model", missing)
    first = col.report(REV, 160 * NS)
    assert list(first["training"][0]["reports"]) == [name]
    assert first["exclusions"][pending]["status"] == "PENDING"
    assert first["exclusions"][empty]["status"] == "NO_TURN"
    group["sessions"].append(damaged)
    (root / damaged).mkdir()
    (root / damaged / ex.turn.NAME).write_text("{}")
    report = col.report(REV, 160 * NS, diagnose=True)
    assert list(report["blocked"]) == [damaged] and report["training"] == []
    group["sessions"].remove(damaged)
    change = True
    with pytest.raises(ValueError, match="TRAINING_CHANGED"):
        col.report(REV, 160 * NS)


def test_comparison_command_rechecks_control_export(study, monkeypatch, capsys, tmp_path):
    import json
    import sys

    s = study
    draft = deepcopy(s.p)
    del draft["learning"]
    export = deepcopy(draft)
    head = digest("head")
    rows = dict(OPEN=dict(event=dict(body=dict(payload=s.payload))))
    series = roles.intake.SimpleNamespace(
        audit=lambda: dict(head=head, program=export), snapshot=lambda: (rows, head, True)
    )
    monkeypatch.setattr(roles.host, "approved", lambda *a, **kw: series)
    monkeypatch.setattr(col.ctl, "command", lambda *a: s.trial.revision if a[-1] == "HEAD" else "")

    def save(name, data):
        path = tmp_path.resolve() / name
        col.ctl.save(path, encode(data))
        return dict(path=str(path), digest=col.ctl.sha(path.read_bytes()))

    seed = save(
        "entry", dict(release={}, program=save("program", draft), rule=save("rule", s.trial.rule))
    )
    monkeypatch.setattr(sys, "argv", ["test", "comparison", seed["path"], seed["digest"]])
    service.orders.main()
    receipt = json.loads(capsys.readouterr().out)
    assert receipt["sha256"] == digest(receipt["body"])
    assert receipt["body"]["learning"] == s.p["learning"]
    assert receipt["body"]["program"] == digest(draft)
    export["rule"] = digest("different")
    with pytest.raises(ValueError, match="EXPORT"):
        service.orders.main()
