"""Private temporary journals and synthetic timestamps. No installed receiver or launch."""

from copy import deepcopy
from decimal import Decimal
import json
from types import SimpleNamespace
import pytest
from nacl.signing import SigningKey
from scripts.ops.autonomy_control_v1 import (
    entwicklung as dev,
    entwicklungsakte as store,
    entwicklungsbetrieb as host,
    studien,
)
from scripts.ops.scheduled_test_slots_v1.journal import Journal, Run
from src.experiments.double_play_comparison_lock_v1 import digest, sealed, encode
from src.ops.filegate_recovery_authority_v1 import _signed
from tests.ops import test_double_play_independent_study_v1 as fixture
from tests.ops import test_double_play_forecast_loop_v1 as history

NS = 10**9
REV = "a" * 40


class Timeline(fixture.Run):
    first = 160
    second = 400


def batch(t, side, session, net=-2):
    pkt, src, target = history.sample(t, net, size=side)
    spec = fixture.paper.CONTRACT.to_dict()
    name = f"scheduled-{session}-s2"
    pkt.update(
        instrument=spec["symbol"],
        session=name,
        unit=spec["contract_size"],
        mark="10",
        currency=spec["quote_currency"],
        fee_rate=fixture.COSTS["taker"],
    )
    src.update(mark="10")
    target["nominal"] = str(
        abs(Decimal(pkt["target"])) * Decimal(pkt["unit"]) * Decimal(pkt["mark"])
    )
    return dict(
        packets=[pkt],
        sources=[src],
        targets=[target],
        session=name,
        group=digest(["train", session]),
    )


@pytest.fixture(scope="module")
def sequence():
    proof = fixture.proof.__wrapped__()
    with pytest.MonkeyPatch.context() as mp:
        a = Timeline(mp, proof)
        events = {}

        def capture(fn):
            original = getattr(dev.study, fn)

            def wrapper(*args, **kwargs):
                events[fn] = (args, kwargs)
                return original(*args, **kwargs)

            mp.setattr(dev.study, fn, wrapper)

        for fn in ("commit_signal", "settle_signal", "accounts"):
            capture(fn)
        a.shadow()
        a.account()
        shadow = events["commit_signal"][1]
        paper = events["accounts"][0][1]
        orig = [batch(10, -1, 80), batch(90, 1, 81)]
        train = dict(
            start_ns=NS, end_ns=165 * NS, data=digest("train"), groups=[x["group"] for x in orig]
        )
        validation = dict(
            start_ns=510 * NS, end_ns=610 * NS, data=digest("validation"), groups=[digest("group")]
        )
        groups = {x["group"]: [digest({k: v for k, v in x.items() if k != "group"})] for x in orig}
        for window in (validation, *a.spec["windows"].values()):
            groups[window["groups"][0]] = [digest(window)]
        rule = sealed(dict(revision=REV, contract=digest(a.contract), fresh_ns=2 * NS))
        payloads = [
            dict(
                request=sealed(a.spec),
                metadata=fixture.paper.CONTRACT.to_dict(),
                originals=orig,
                groups=groups,
                judgment=proof[0],
                trace=proof[1].model_dump(mode="json", by_alias=True),
                train=train,
                validation=validation,
                embargo_ns=NS,
            ),
            dict(
                registration=shadow["order"]["body"]["registration"],
                expected="0.01",
                target_ns=242 * NS,
            ),
            dict(selection=shadow["selection"]["body"]),
            shadow["observation"]["body"],
            dict(
                outcome=events["settle_signal"][0][2],
                reference=events["settle_signal"][1]["reference"],
            ),
            dict(registration=paper["order"]["body"]["registration"]),
            dict(selection=paper["selection"]["body"]),
            dict(tape=paper["tape"]),
            dict(
                rule=rule,
                train=train,
                validation=validation,
                delay_ms=1500,
                packet_bytes=256000,
                request=dict(
                    embargo_ns=NS,
                    issued_ns=620 * NS,
                    regimes=["test"],
                    model=a.spec["model"],
                    contract=digest(a.contract),
                    currency=a.contract["currency"],
                    instrument=a.contract["instrument"],
                ),
            ),
        ]
        for i, k, source, key in [(4, 1, shadow, "outcome"), (7, 2, paper, "tape")]:
            w = a.spec["windows"][str(k)]
            sel = source["selection"]
            payloads[i]["lineage"] = dict(
                session=sel["body"]["session"],
                data=w["data"],
                selection=sel["sha256"],
                original=payloads[i][key]["sha256"],
                groups={g: groups[g] for g in w["groups"]},
            )
        return json.loads(encode(payloads))


@pytest.fixture
def lab(tmp_path, sequence, monkeypatch):
    roles = {k: SigningKey.generate() for k in ("mandate", "producer", "reviewer")}
    for name in ("records", "control"):
        (tmp_path / name).mkdir(mode=0o700)
    cfg = dict(
        revision=REV,
        authority="NONE",
        identity=digest("test"),
        canonical="TEST",
        records=str(tmp_path / "records"),
        control=str(tmp_path / "control"),
        reserve_ns=NS,
        expires_ns=700 * NS,
        request=sequence[0]["request"]["sha256"],
        groups=digest(sequence[0]["groups"]),
        keys={k: v.verify_key.encode().hex() for k, v in roles.items()},
    )
    now = [166]
    for mod in (dev.study, dev.study.lock, dev.study.shadow, dev.study.registration, store, host):
        monkeypatch.setattr(mod, "time_ns", lambda: now[0] * NS)

    def verified(root, *args, **kwargs):
        return dev.study.shadow.settle(*args, **kwargs)

    monkeypatch.setattr(dev.signals.signals, "verified_return", verified)
    monkeypatch.setattr(host, "returned", lambda *a: None)

    def open_store():
        return store.Series(cfg, REV)

    def event(i, p):
        action = store.FLOW[i]
        now[0] = [166, 170, 174, 181, 245, 410, 414, 484, 621][i]
        b = dict(
            series=digest(cfg),
            previous=open_store().snapshot()[1],
            action=action,
            issued_ns=now[0] * NS,
            expires_ns=690 * NS,
            payload=p,
        )
        return b if action not in store.ROLES else _signed(b, roles[store.ROLES[action]])

    def ack(i):
        s = open_store()
        row = store.packet(s.root / f"{i:02d}-{store.FLOW[i]}.json")
        return _signed(dict(series=s.key, index=i, record=row), roles["reviewer"])

    return SimpleNamespace(cfg=cfg, roles=roles, event=event, ack=ack, open=open_store, now=now)


def test_commit_restart_every_step(lab, sequence, monkeypatch):
    def interrupted(*a, **kw):
        raise InterruptedError

    for i, p in enumerate(sequence):
        e = lab.event(i, p)

        def advance():
            return lab.open().advance(e, gate=lambda: None, select=i in (2, 6))

        with monkeypatch.context() as mp:
            mp.setattr(store.os, "link", interrupted)
            with pytest.raises(InterruptedError):
                advance()
        assert len(lab.open().snapshot()[0]) == i
        original = store.write

        def crash(*args):
            original(*args)
            interrupted()

        with monkeypatch.context() as mp:
            mp.setattr(store, "write", crash)
            with pytest.raises(InterruptedError):
                advance()
        rows, head, confirmed = lab.open().snapshot()
        assert not confirmed and len(rows) == i + 1
        if i in (2, 6):
            with pytest.raises(ValueError, match="DUPLICATE_START"):
                advance()
        else:
            assert advance() == head
        with pytest.raises(ValueError):
            lab.open().advance({}, gate=lambda: None)
        ack = lab.ack(i)
        assert lab.open().confirm(ack) == lab.open().confirm(ack) == head
    rows, _, verified = lab.open().snapshot()
    assert verified and rows["PAPER"]["result"]["state"]["body"]["next"] == "FREEZE"
    result = rows["EXPORT"]["result"]
    assert result["receipt"]["sides"] == dict(LONG=1, SHORT=1)
    assert dev.finish(lab.cfg, rows, sequence[-1]) == result
    assert lab.open().audit()["program"] == result["program"]

    def quotes(p):
        return [
            Decimal(
                dev.frame.forecast(
                    dev.frame.policy(p),
                    "EXIT",
                    str(-v),
                    "simulated",
                    str(v),
                    dict(raw=dict(mark=[dict(markPx="10")])),
                    750,
                    800,
                    dict(body=dict(session="scheduled-103-s5", candidate=digest("candidate"))),
                )["expected_net_quote"]
            )
            for v in (1, -1)
        ]

    program = result["program"]
    assert quotes(program) == [-2, -2]
    original = sequence[0]
    alt = [original["originals"][0], batch(90, 1, 81, 3)]
    prior = rows["PAPER"]["result"]["result"]
    altered = deepcopy(program)
    altered["originals"]["paper"] = dev.frame.prepare(
        program, dev.episodes(alt), original["metadata"], prior, delay_ms=1500
    )
    assert quotes(altered) == [3, -2]
    with pytest.raises(ValueError):
        dev.frame.prepare(
            program,
            dev.episodes(alt),
            original["metadata"],
            rows["SHADOW"]["result"]["result"],
            delay_ms=1500,
        )
    (lab.open().root / "08-EXPORT.json").unlink()
    with pytest.raises(ValueError, match="CHAIN"):
        lab.open().snapshot()


def test_refusals(lab, sequence):
    s = lab.open()
    with s.locked(), pytest.raises(BlockingIOError):
        lab.open().advance({}, gate=lambda: None)
    with pytest.raises(ValueError):
        store.Series(lab.cfg, "c" * 40)
    event = lab.event(0, sequence[0])
    with pytest.raises(ValueError, match="SIGNATURE"):
        s.advance(_signed(event["body"], lab.roles["producer"]), gate=lambda: None)
    lab.now[0] = 690
    with pytest.raises(ValueError, match="COMMAND"):
        s.advance(event, gate=lambda: None)
    lab.now[0] = 166
    for fault in ("archive", "side", "historical", "join", "groups", "clock"):
        p = deepcopy(sequence[0])
        x = p["originals"][0]
        if fault == "archive":
            x["packets"][0]["mark"] = "13"
        if fault == "side":
            x.update(batch(10, 1, 80))
        if fault == "historical":
            x.update(batch(10, -1, 80))
            x["session"] = x["packets"][0]["session"] = "scheduled-50100783401-s2"
        if fault == "join":
            x["sources"][0]["decision"] = "else"
        if fault == "clock":
            p["validation"]["start_ns"] = 495 * NS
        if fault == "groups":
            p["groups"][p["validation"]["groups"][0]] = p["groups"][x["group"]]
        if fault != "archive":
            p["groups"][x["group"]] = [digest({k: v for k, v in x.items() if k != "group"})]
        with pytest.raises(ValueError):
            dev.begin(dict(lab.cfg, groups=digest(p["groups"])), p)
    assert s.snapshot() == ({}, s.key, True)


def test_reservations(tmp_path, monkeypatch):
    import time

    journal = Journal(tmp_path / "queue")
    journal.initialize(500)
    now = int(time.time()) + 1
    monkeypatch.setattr(time, "time", lambda: now + 1)
    for slot in (1, 2):
        run = Run(200 + slot, REV, now, 1)
        record = dict(
            study=digest("series"),
            block=0,
            slot=slot,
            signal="development_v1",
            identity=run.identity(),
            revision=REV,
            head=digest(slot),
        )
        assert studien.selection([1, 2], record) == [slot]
        with pytest.raises(Exception, match="SCOPE"):
            studien.selection([1, 2, 4, 5], record)
        assert journal.enqueue(run, requested=[slot], study=record)
        assert studien.reservation(journal, run) == record
        assert journal.plan(run)["requested"] == [slot]
        other = Run(400 + slot, REV, now, 1)
        assert (
            journal.enqueue(other, requested=[slot], study=dict(record, identity=other.identity()))
            is None
        )


def test_receiver_selects_once(monkeypatch, lab, sequence, tmp_path):
    import time
    from contextlib import nullcontext
    from scripts.ops.scheduled_test_slots_v1 import journal as journal_module
    from datetime import datetime, timezone

    monkeypatch.setattr(host.ctl, "receiver", tmp_path)
    monkeypatch.setattr(host.ctl, "work_section", lambda *a, **kw: nullcontext())
    monkeypatch.setattr(host.ctl, "paused", lambda: False)
    monkeypatch.setattr(host, "current", lambda rev: lab.open())
    monkeypatch.setattr(host, "gate", lambda series: None)
    monkeypatch.setattr(host, "DURATION", 70)
    monkeypatch.setattr(time, "time", lambda: lab.now[0])
    monkeypatch.setenv(host.FLAG, "1")
    monkeypatch.setenv("PEAK_TRADE_PAPER_ONLY", "1")
    journal = Journal(tmp_path / "receiver")
    journal.initialize(500)
    host.ctl.dump(journal.root / "active-slots.json", dict(revision=REV, slots=[1, 2]))
    inputs = SimpleNamespace(
        workers=SimpleNamespace(active={}), schedule=lambda j, r, _: j.plan(r)["requested"]
    )
    for i, p in enumerate(sequence[:7]):
        event = lab.event(i, p)
        if i not in (2, 6):
            lab.open().advance(event, gate=lambda: None)
        else:
            slot = 1 if i == 2 else 2
            run = Run(100 + slot, REV, lab.now[0] - 3, 1)
            item = dict(
                repository=dict(full_name=journal_module.PROJECT),
                head_repository=dict(full_name=journal_module.PROJECT),
                path=journal_module.WORKFLOW,
                workflow_id=journal_module.WORKFLOW_ID,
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
            monkeypatch.setattr(
                host.receiver, "_deliveries", lambda rev: dict(workflow_runs=[item])
            )
            monkeypatch.setattr(host.receiver, "checked_run", lambda *a, **kw: run)
            assert host.poll(journal, REV, inputs) == {run.id: [slot]}
            for other in {1, 2, 4, 5} - {slot}:
                assert host.host.drive(journal, run, other, None) == "NOT_REQUESTED"
            root = journal.root / run.session(slot)
            root.mkdir()
            journal.change(run, slot, "QUEUED", "PREPARING")
            cfg = dict(
                lane=f"LANE_{slot}",
                session_id=root.name,
                native_instrument_id="TEST",
                canonical_instrument_id="TEST",
            )
            b = dict(config=cfg, profile_digest=None, dispatch_at=run.created + 1)
            journal.change(run, slot, "PREPARING", "STARTING", binding=b)
            starts = []
            original = host.binding
            with monkeypatch.context() as mp:
                mp.setattr(host, "binding", lambda *a: dict(b, config=dict(cfg, lane="LANE_4")))
                with pytest.raises(ValueError, match="LANE"):
                    studien.dispatch(None, root, lambda: starts.append(slot))
            assert original is host.binding
            monkeypatch.setattr(host, "time_ns", lambda: p["selection"]["start_ns"])
            studien.dispatch(None, root, lambda: starts.append(slot))
            with pytest.raises(ValueError, match="START"):
                studien.dispatch(None, root, lambda: starts.append(slot))
            assert starts == [slot] and host.poll(journal, REV, inputs) == {}
            monkeypatch.setattr(host, "time_ns", lambda: lab.now[0] * NS)
            journal.change(run, slot, "STARTING", "RETURNED")
        lab.open().confirm(lab.ack(i))


def test_reject_unproven_pair(monkeypatch, lab, sequence):
    for i, p in enumerate(sequence[:8]):

        def attempt(payload):
            e = lab.event(i, payload)
            lab.open().advance(e, gate=lambda: None, select=i in (2, 6))

        if i == 1:
            with pytest.raises(ValueError):
                attempt(dict(p, target_ns=1))
        if i == 2:
            with pytest.raises(ValueError):
                attempt(dict(selection=dict(p["selection"], slot=4)))
        if i == 3:
            bad = deepcopy(p)
            bad["case"]["fill_cutoff"] += 0.000000001
            with pytest.raises(ValueError):
                attempt(bad)
        if i == 4:
            with monkeypatch.context() as mp:
                mp.setattr(host, "returned", lambda *a: store.check(False, "RETURN"))
                with pytest.raises(ValueError, match="RETURN"):
                    attempt(p)
        if i == 5:
            with pytest.raises(ValueError, match="PREDECESSOR"):
                attempt(dict(registration=dict(p["registration"], plan=digest(4))))
        if i == 7:
            t = deepcopy(p["tape"]["body"])
            t["events"].pop()
            with pytest.raises(ValueError):
                attempt(dict(tape=sealed(t), lineage=dict(p["lineage"], original=digest(t))))
            with pytest.raises(ValueError, match="ORIGINAL"):
                attempt(dict(p, lineage=dict(p["lineage"], groups={})))
        attempt(p)
        lab.open().confirm(lab.ack(i))


def test_private_release_and_pauses(lab, tmp_path, monkeypatch):
    cfg = tmp_path / "cfg.json"
    host.ctl.dump(cfg, lab.cfg)
    ref = dict(path=str(cfg), digest=host.ctl.sha(cfg.read_bytes()))
    item = dict(paper_only=True, development=ref)
    assert host.manifest(item, REV, [1, 2]).key == lab.open().key
    for slots in ([1], [2], [1, 2, 3], [1, 2, 4, 5]):
        with pytest.raises(ValueError, match="SCOPE"):
            host.manifest(item, REV, slots)
    with pytest.raises(ValueError, match="SCOPE"):
        host.manifest(dict(item, study={}), REV, [1, 2])
    host.ctl.dump(cfg, {})
    with pytest.raises(ValueError, match="MANIFEST"):
        host.manifest(item, REV, [1, 2])
    monkeypatch.setattr(host.ctl, "receiver", tmp_path)
    monkeypatch.setattr(host.ctl, "learning", tmp_path / "learning")
    monkeypatch.setattr(host.ctl, "directory", tmp_path)
    monkeypatch.setattr(host.host, "clean_revision", lambda rev: None)
    (tmp_path / "PAUSE").touch()
    with pytest.raises(ValueError, match="HOST_WATCH_DISABLED"):
        host.current(REV)
    monkeypatch.setattr(host.ctl, "head", lambda: "b" * 40)
    with pytest.raises(ValueError, match="REVISION"):
        host.gate(lab.open())


def test_approval_and_control_fork(lab, sequence):
    event = lab.event(0, sequence[0])
    s = lab.open()
    s.advance(event, gate=lambda: None)
    ack = lab.ack(0)
    with pytest.raises(ValueError, match="SIGNATURE"):
        s.confirm(_signed(ack["body"], lab.roles["mandate"]))
    s.confirm(ack)
    e = lab.event(1, sequence[1])
    with pytest.raises(ValueError, match="COMMAND"):
        s.advance(_signed(dict(e["body"], previous=s.key), lab.roles["mandate"]), gate=lambda: None)
    copy = s.control / "00-OPEN.json"
    copy.write_bytes(encode(_signed(dict(ack["body"], index=1), lab.roles["reviewer"])))
    with pytest.raises(ValueError, match="COPY"):
        lab.open().snapshot()
