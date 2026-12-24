"""Ephemeral offline intake and Paper-2-only journal. No installed services."""

from contextlib import nullcontext
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timezone
import json
from pathlib import Path
import time
from types import SimpleNamespace
import pytest
from nacl.signing import SigningKey
from scripts.ops.autonomy_control_v1 import (
    auftragspruefung as orders,
    erhebung as collection,
    entwicklungsbetrieb as host,
    studien,
    trainingsoriginale as ex,
    steuerung as ctl,
)
from scripts.ops.scheduled_test_slots_v1 import journal as j
from src.experiments.double_play_comparison_lock_v1 import digest, encode
from src.ops.filegate_recovery_authority_v1 import _signed
from tests.ops import test_development_series_v1 as fixture
from tests.ops.test_scheduled_double_play_v1 import point

NS = 10**9
REV = "a" * 40


@pytest.fixture
def lab(tmp_path, monkeypatch):
    def save(name, data):
        path = tmp_path / name
        ctl.save(path, encode(data))
        return dict(path=str(path), digest=ctl.sha(path.read_bytes()))

    now = [166]
    for owner in (host, orders, collection, orders.dev.study):
        monkeypatch.setattr(owner, "time_ns", lambda: now[0] * NS)
    keys = {k: SigningKey.generate() for k in orders.NAMES}
    public = {k: v.verify_key.encode().hex() for k, v in keys.items()}
    active = save("active", dict(status="ACTIVE", generation=digest("one")))

    def register(purpose, change=None):
        r = dict(
            keys=public.copy(),
            custodians={k: k for k in keys},
            purpose=purpose,
            revision=REV,
            start_ns=NS,
            expires_ns=20000 * NS,
            active=active,
        )
        if change:
            change(r)
        proofs = {}
        for role, key in keys.items():
            checks = {
                task: save(
                    purpose + role + task,
                    dict(
                        check=task,
                        role=role,
                        passed=True,
                        key=public[role],
                        generation=digest("one"),
                        revision=REV,
                        purpose=purpose,
                    ),
                )
                for task in orders.CHECKS
            }
            proofs[role] = _signed(dict(role=role, register=digest(r), checks=checks), key)
        review = _signed(dict(register=digest(r), proofs=digest(proofs)), keys["reviewer"])
        return save(purpose, dict(register=r, proofs=proofs, review=review))

    return SimpleNamespace(**locals())


@pytest.mark.parametrize(
    "fault",
    [
        "same-person",
        "same-key",
        "expiry",
        "withdraw",
        "purpose",
        "changed",
        "proof",
        "review",
        "missing",
        "generation",
    ],
)
def test_role_gates(lab, fault):
    def change(r):
        if fault == "same-person":
            r["custodians"]["producer"] = " Reviewer "
        if fault == "same-key":
            r["keys"]["mandate"] = r["keys"]["producer"]

    ref = lab.register("DEVELOP", change)
    doc = orders.load(ref)
    if fault == "expiry":
        lab.now[0] = 20000
    if fault == "withdraw":
        Path(lab.active["path"]).unlink()
    if fault == "changed":
        lab.save("DEVELOP", {})
    if fault == "proof":
        lab.save("DEVELOPmandatewithdraw", {})
    if fault == "review":
        doc["review"] = _signed(doc["review"]["body"], lab.keys["producer"])
        ref = lab.save("DEVELOP", doc)
    if fault == "missing":
        del doc["proofs"]["producer"]
        ref = lab.save("DEVELOP", doc)
    if fault == "generation":
        lab.save("active", dict(status="ACTIVE", generation=digest("two")))
    with pytest.raises((ValueError, FileNotFoundError)):
        orders.roles(ref, REV, "COLLECT" if fault == "purpose" else "DEVELOP")


def release(lab):
    ref = lab.register("COLLECT")
    roles = orders.roles(ref, REV, "COLLECT")
    cfg = dict(
        revision=REV,
        identity=digest(roles),
        instruments=[
            dict(
                canonical="okx_eea:linear_perpetual:TEST:USDT:USDT:test-usdt-swap",
                native="TEST-USDT-SWAP",
            )
        ],
        generation=digest("one"),
        previous=None,
        reserve_ns=NS,
        authority="NONE",
        start_ns=2 * NS,
        end_ns=10000 * NS,
        max_sessions=1,
    )
    mandate = _signed(cfg, lab.keys["mandate"])
    review = _signed(dict(collection=digest(mandate), roles=digest(roles)), lab.keys["reviewer"])
    return dict(
        paper_only=True,
        collection=dict(roles=ref, order=lab.save("order", dict(mandate=mandate, review=review))),
    )


def test_collection(lab, tmp_path, monkeypatch):
    item = release(lab)

    def current(rev):
        return collection.manifest(item, rev, [2])

    c = current(REV)
    for slots in ([1, 2], [3], [2, 4, 5]):
        with pytest.raises(ValueError, match="SCOPE"):
            collection.manifest(item, REV, slots)
    monkeypatch.setattr(collection, "current", current)
    monkeypatch.setattr(ctl, "receiver", tmp_path)
    monkeypatch.setattr(ctl, "paused", lambda: False)
    monkeypatch.setattr(ctl, "work_section", lambda *a, **kw: nullcontext())
    monkeypatch.setattr(time, "time", lambda: lab.now[0])
    monkeypatch.setenv(collection.FLAG, "1")
    journal = j.Journal(tmp_path / "receiver")
    journal.initialize(500)
    lab.now[0] = 170
    ctl.dump(journal.root / "active-slots.json", dict(revision=REV, assignments=j.assignments([2])))
    inputs = SimpleNamespace(
        workers=SimpleNamespace(active={}), schedule=lambda db, r, _: db.plan(r)["requested"]
    )
    run = j.Run(10, REV, 169, 1)
    source = dict(
        repository=dict(full_name=j.PROJECT),
        head_repository=dict(full_name=j.PROJECT),
        path=j.WORKFLOW,
        workflow_id=j.WORKFLOW_ID,
        event="schedule",
        id=run.id,
        head_branch="main",
        head_sha=REV,
        status="completed",
        conclusion="success",
        run_attempt=1,
        created_at=datetime.fromtimestamp(run.created, timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%S%z"
        ),
        display_title=host.receiver.FIVE_SLOT_TITLE,
    )
    monkeypatch.setattr(host.receiver, "_deliveries", lambda rev: dict(workflow_runs=[source]))
    monkeypatch.setattr(host.receiver, "checked_run", lambda *a, **kw: run)
    collection.ledger.accept(journal, c)
    pair = c.cfg["instruments"][0]
    cfg = dict(
        lane="LANE_2",
        session_id=run.session(2),
        native_instrument_id=pair["native"],
        canonical_instrument_id=pair["canonical"],
        surface="PAPER_EXCHANGE",
        authority="NONE",
        n5_source=dict(repository_sha=REV),
    )
    monkeypatch.setattr(host.host, "selection", lambda *a: cfg)
    inputs.preview = lambda *a: SimpleNamespace(sources=lambda j: {})
    assert collection.poll(journal, REV, inputs) == {10: [2]}
    inputs.workers.active[2] = SimpleNamespace(done=lambda: False)
    assert collection.poll(journal, REV, inputs) == {}
    for slot in (1, 4, 5):
        assert host.host.drive(journal, run, slot, None) == "NOT_REQUESTED"
    assert journal.plan(run)["requested"] == [2]
    other = j.Run(11, REV, 169, 1)
    assert (
        journal.enqueue(
            other,
            requested=[2],
            study=collection.reservation(c, other, dict(cfg, session_id=other.session(2))),
        )
        is None
    )
    root = journal.root / run.session(2)
    root.mkdir()
    journal.change(run, 2, "QUEUED", "PREPARING")
    journal.change(
        run,
        2,
        "PREPARING",
        "STARTING",
        binding=dict(config=cfg, profile_digest=None, dispatch_at=170),
    )
    starts = []
    studien.dispatch(None, root, lambda: starts.append(2))
    with pytest.raises(ValueError, match="ALREADY_STARTED"):
        studien.dispatch(None, root, lambda: starts.append(2))
    assert starts == [2]
    assert not collection.eligible(c, j.Run(10, REV, 169, 2), 500)
    lab.now[0] = 2800
    assert not collection.eligible(c, run, 5000)


def history(t, side, end=61):
    p = replace(point(t, 100, switch=True, old=-side, target=side), stamp=t + 0.2)
    last = point(t + end, 110, old=side, target=-side)
    proof = dict(
        trigger=t,
        trigger_mark=digest(t),
        execution_mark=digest(t),
        book=digest("book"),
        review=None,
    )
    return [p, last], {p.decision: proof}


def test_measures():
    meta = dict(symbol="TEST", quote_currency="USD")
    for side in (-1, 1):
        for lag, label in ((61, "MEASURED"), (66, "LATE"), (50, "END")):
            points, evidence = history(10, side, lag)
            data, counts = ex.export("scheduled-10-s2", meta, points, evidence)
            (target,) = data["targets"]
            assert target["window_status"] == label
            assert counts[target["side"]]["measured"] == int(label == "MEASURED")
            if label == "MEASURED":
                assert set(data["sources"][0]["windows"]["60"]["legs"]) == {
                    "close",
                    "turn",
                    "hold",
                    "turn_end",
                    "recorded_end",
                }
            with pytest.raises(ValueError, match="BOOKING"):
                ex.export(
                    "scheduled-10-s2", meta, [replace(points[0], booked=0), points[1]], evidence
                )
    first, a = history(10, 1)
    second, b = history(90, -1)
    a["10"]["review"] = dict(confirmed=False)
    data, counts = ex.export("scheduled-10-s2", meta, first + second, {**a, **b})
    assert not data["packets"] and counts["LONG"]["veto"] == counts["SHORT"]["after_veto"] == 1


@pytest.fixture(scope="module")
def sequence():
    return fixture.sequence.__wrapped__()


def test_order(lab, tmp_path, sequence, monkeypatch):
    p = deepcopy(sequence[0])
    spec = p["request"]["body"]
    spec["windows"]["1"]["end_ns"] = 7500 * NS
    spec["windows"]["2"].update(start_ns=8000 * NS, end_ns=16000 * NS)
    spec["terms"].update(funding_due=10000, end=15000)
    p["validation"].update(start_ns=17000 * NS, end_ns=18000 * NS)
    for name in ("records", "control"):
        (tmp_path / name).mkdir(mode=0o700)
    for group in p["train"]["groups"]:
        del p["groups"][group]
    arms = {
        role: dict(
            experiment_id=v["experiment"],
            parameters=dict(
                question=spec["pair"]["question"],
                policy=json.loads(orders.dev.study.lock.policy_bytes(role)),
            ),
        )
        for role, v in spec["pair"]["arms"].items()
    }
    model = dict(method="test", version=1, source=digest("model"), known_ns=NS)
    seed = dict(
        roles=lab.register("DEVELOP"),
        canonical="CAN",
        control=str(tmp_path / "control"),
        records=str(tmp_path / "records"),
        open_expires_ns=170 * NS,
        expires_ns=19000 * NS,
        reserve_ns=NS,
        version=spec["pair"]["compatibility"]["version"],
        sessions=["scheduled-80-s2", "scheduled-81-s2"],
        arms=arms,
        model=model,
        approval=dict(
            question=spec["pair"]["question"],
            model=digest(model),
            instrument="TEST",
            purpose="DEVELOP",
            authority="NONE",
            revision=REV,
        ),
        policies={
            k: spec["contract"][k]
            for k in ("risk_policy", "portfolio", "selector", "rotation", "risk_budget")
        },
        **{k: spec[k] for k in ("terms", "trained_ns", "registered_ns", "windows")},
        **{
            k: p[k]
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
    data = {}
    for name, t, side in zip(seed["sessions"], [10, 90], [-1, 1], strict=True):
        points, proof = history(t, side)
        batch, counts = ex.export(name, p["metadata"], points, proof)
        data[name] = dict(batch, group=digest(name))

    def collect(sessions, *a):
        return [deepcopy(data[k]) for k in sessions], {k: digest(data[k]) for k in sessions}

    monkeypatch.setattr(ex, "collect", collect)
    draft = orders.prepare(seed, REV)["body"]
    ref = lab.save("manifest", draft["manifest"])
    release = dict(paper_only=True, development=dict(ref, roles=seed["roles"]))
    series = host.approved(release, REV, [1, 2])
    event = _signed(draft["command"], lab.keys["mandate"])
    assert orders.verify_command(series, event) == draft["audit"]
    with pytest.raises(ValueError, match="SIGNATURE"):
        orders.verify_command(series, _signed(draft["command"], lab.keys["producer"]))
    assert not list(series.root.iterdir()) and not list(series.control.iterdir())
    data[seed["sessions"][0]]["targets"][0]["nominal"] = "999"
    with pytest.raises(ValueError, match="ORIGINALS"):
        orders.verify_command(series, event)
    with pytest.raises(ValueError, match="ARM"):
        orders.prepare(dict(seed, arms=dict.fromkeys(arms, arms["baseline"])), REV)
    lab.save("active", dict(status="WITHDRAWN"))
    with pytest.raises(ValueError, match="CHANGED"):
        host.approved(release, REV, [1, 2])


def test_receipt_reconstruction(tmp_path, monkeypatch):
    name = "scheduled-80-s2"
    meta = dict(symbol="TEST", quote_currency="USD")
    points, proof = history(10, 1)
    points[1] = replace(points[1], episode="next")
    published = ex.turn.research.measure(points)
    plan = dict(
        batch=dict(
            created=1,
            attempt=1,
            instrument="CAN",
            native="TEST",
            projection=digest(name),
            admission=digest("admitted"),
            rows=published[:1],
        )
    )
    model = dict(
        session=name, contract=dict(revision=REV, contract=meta), study=ex.turn.digest_v1(plan)
    )
    root = tmp_path / name
    root.mkdir()
    ctl.dump(root / ex.turn.NAME, dict(body=plan, sha256=ex.turn.digest_v1(plan)))
    ctl.dump(root / ex.turn.turn.MODEL, dict(body=model, sha256=ex.turn.digest_v1(model)))
    monkeypatch.setattr(ctl, "learning", tmp_path)
    snapshot = ex.turn.bridge.file_snapshot(list(root.iterdir()))
    monkeypatch.setattr(ex.turn, "model_snapshot", lambda *a: snapshot)
    monkeypatch.setattr(
        ex.turn.bridge, "_projection", lambda *a: dict(content_digest=digest(name), packet={})
    )
    monkeypatch.setattr(ex.turn, "capture", lambda *a: points)
    monkeypatch.setattr(ex, "proofs", lambda *a: proof)
    batches, reports = ex.collect([name], REV, "CAN", meta, 160 * NS)
    assert reports[name]["counts"]["LONG"]["measured"] == 1
    assert reports[name]["group"] == batches[0]["group"]
    for names in ([name, name], ["scheduled-80-s5"], ["scheduled-49845966406-s2"]):
        with pytest.raises(ValueError, match="SESSION"):
            ex.collect(names, REV, "CAN", meta, 160 * NS)
    with pytest.raises(ValueError, match="PROFILE"):
        ex.collect([name], "b" * 40, "CAN", meta, 160 * NS)
    with pytest.raises(ValueError, match="SCOPE"):
        ex.collect([name], REV, "OTHER", meta, 160 * NS)
    changed = deepcopy(published)
    changed[0]["windows"]["60"]["turn_minus_exit"] = "99"
    with pytest.raises(ValueError, match="CASH"):
        ex.compare_receipt(batches[0], changed)
    ctl.dump(root / ex.turn.NAME, dict(body=plan, sha256=ex.turn.digest_v1(plan)))
    with pytest.raises(ValueError, match="CHANGED"):
        ex.collect([name], REV, "CAN", meta, 160 * NS)
