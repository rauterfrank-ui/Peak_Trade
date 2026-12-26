"""Signed follow-ups on private journals and real test N5 publications. No launch or transport."""

from datetime import datetime, timezone
from pathlib import Path
import json

import pytest

from scripts.ops.paper_evidence_v1 import continuation as c, service, supervisor
from tests.ops import test_paper_followup_selection_v1 as sel

pytestmark = pytest.mark.usefixtures("n1_path_reservation")
a, h = sel.a, sel.handover.h


def register(x):
    subject = c.request(*x.args, **x.options)
    signatures = a.sign(x.case.keys, subject)
    pin = c.register(*x.args, signatures=signatures, **x.options)
    trust = a.checked(x.case.preview / "preview.json", x.case.pin)["trust"]
    root = Path(trust["supervisor"])
    record = supervisor._schedule(root, pin)
    assert c._subject({k: v for k, v in record.items() if k != "registration"}) == subject
    return root, pin, record


@pytest.mark.parametrize("count", [1, 2])
def test_registration(tmp_path, monkeypatch, count):
    x = sel.scenario(tmp_path, monkeypatch, count)
    before = sel.handover.chain.snapshot(tmp_path)
    root, pin, record = register(x)
    after = sel.handover.chain.snapshot(tmp_path)
    assert after.keys() - before.keys() == {root / "schedule.json"}
    assert all(after[k] == v for k, v in before.items())
    assert record["trust"]["batch"]["slots"] == [1, 2, 4, 5]
    assert record["trust"]["batch"]["key"] == record["trust"]["calendar"]["development"][count]
    assert not x.case.job.launch.actions
    supervisor._recheck(record)
    assert sel.handover.chain.snapshot(tmp_path) == after
    c.current(record)


def simulated_receiver(mp, trust, at, *, pid=123):
    mp.setattr(supervisor, "time", lambda: at)
    mp.setattr(h, "time", lambda: at)
    mp.setattr(a.time, "time", lambda: at)
    mp.setattr(a.scope, "time", lambda: at)
    mp.setattr(h.ctl, "host_plan", lambda rev: json.loads(h.markers(trust)["enabled.json"]))
    h.ctl.dump(
        h.ctl.receiver / "status.json",
        dict(
            state="POLL_OK",
            revision=trust["revision"],
            runs={},
            pid=pid,
            utc=datetime.fromtimestamp(at, timezone.utc).isoformat(),
        ),
    )


@pytest.mark.parametrize("count", [1, 2])
def test_operator_receipt(tmp_path, monkeypatch, count):
    audit = supervisor.audit_handoff
    x = sel.scenario(tmp_path, monkeypatch, count)
    root, pin, record = register(x)
    trust = record["trust"]
    args = dict(anchors=trust["keys"], preview_pin=x.case.pin, schedule_pin=pin)
    stamp = trust["batch"]["opens"]
    run = a.manual.Run(trust["batch"]["run"], trust["revision"], stamp, 1)
    # The launchctl double reads one fixed local path. Mirror its output for this
    # specific schedule. All files and status changes are in the temporary tree.
    sandbox = sel.handover.rollback.sandbox
    launch = h.ctl.command
    assert isinstance(launch, sandbox.Launch) and launch.base.is_relative_to(tmp_path)
    assert all(
        path.is_relative_to(tmp_path)
        for path in (h.ctl.receiver, h.ctl.learning, h.ctl.directory, h.ctl.agents, root)
    )
    raw = service.template(root, pin)
    h.ctl.save(root / "service.plist", raw)
    mirror = launch.base / "supervisor/service.plist"
    h.ctl.save(mirror, raw)
    output = launch("launchctl", "print", h.ctl.domain + "/" + service.LABEL)
    launch.change[service.LABEL] = output.replace(str(mirror), str(root / "service.plist"))
    supervisor._recheck(record)
    service.retain(root / "service-claim.json", service._claim(pin, a.digest(trust)))
    simulated_receiver(monkeypatch, trust, sel.clock)
    with supervisor._lease(root, pin) as (owner, key):
        supervisor._publish(record, owner, key, sel.clock)
        supervisor.ready(trust, **args)
        from types import SimpleNamespace

        sandbox.activate_double(SimpleNamespace(base=launch.base, trust=trust))
        simulated_receiver(monkeypatch, trust, stamp, pid=27)
        supervisor._publish(record, owner, key, stamp)
        result = supervisor.handoff(trust, **args)
        assert result["authority"] == result["request"]["authority"] == "NONE"
        assert result["request"]["run"] == run.id
        supervisor.require_handoff(trust, run)
        for lane in (2, 5):
            cfg = a.manual.host.selection(run, lane, x.options["sources"])
            c.dispatch(trust, pin, lane=lane, config=cfg)
            with pytest.raises(ValueError, match="SELECTION_CHANGED"):
                c.dispatch(trust, pin, lane=lane, config=dict(cfg, lane="LANE_3"))
    assert audit(trust, run, x.case.pin) == result["receipt"]
    assert h.journal() == x.options["journal_pin"]
    assert not x.case.job.launch.actions


def test_only_exact_independent_registration(tmp_path, monkeypatch):
    x = sel.scenario(tmp_path, monkeypatch)
    subject = c.request(*x.args, **x.options)
    correct = a.sign(x.case.keys, subject)
    before = sel.handover.chain.snapshot(tmp_path)
    for signatures, error in (
        (None, "REGISTRATION_SIGNATURES"),
        (x.options["endorsement"], "SIGNATURE_SCOPE"),
        (x.options["review"]["signatures"], "SIGNATURE_SCOPE"),
        (a.sign(x.case.keys, subject, ("producer", "reviewer")), "ROLES"),
        (a.sign(x.case.keys, dict(subject, record="0" * 64)), "SIGNATURE_SCOPE"),
        (a.sign(x.case.keys, dict(subject, automatic_followup=True)), "SIGNATURE_SCOPE"),
    ):
        with pytest.raises(ValueError, match=error):
            c.register(*x.args, signatures=signatures, **x.options)
    with pytest.raises(ValueError, match="JOURNAL_CHANGED"):
        c.register(*x.args, signatures=correct, **dict(x.options, journal_pin="0" * 64))
    assert before == sel.handover.chain.snapshot(tmp_path)
    revoked = x.case.preview / (a.digest(subject) + ".revoked")
    revoked.touch()
    with pytest.raises(ValueError, match="REVOKED"):
        c.register(*x.args, signatures=correct, **x.options)
    revoked.unlink()
    assert before == sel.handover.chain.snapshot(tmp_path)
    pin = c.register(*x.args, signatures=correct, **x.options)
    with pytest.raises(ValueError, match="OCCUPIED"):
        c.register(*x.args, signatures=correct, **x.options)
    record = supervisor._schedule(x.case.root / "supervisor-1", pin)
    with pytest.raises(ValueError, match="FOLLOWUP_REQUIRED"):
        c.verify_record({k: v for k, v in record.items() if k != "registration"})
    with pytest.raises(ValueError, match="SIGNATURE_SCOPE"):
        c.verify_record(dict(record, continuation=dict(record["continuation"], revocations=[])))
    assert not x.case.job.launch.actions


def test_history_is_ordered_and_replayed(tmp_path, monkeypatch):
    x = sel.scenario(tmp_path, monkeypatch, 2)
    review = x.options["review"]
    first, second = review["refs"]
    for refs, reason in (
        ([], "FOLLOWUP_PHASE"),
        ([first], "PHASE"),
        ([first, first], "PHASE"),
        ([second, first], "PHASE"),
        ([first, dict(second, review=first["review"])], "ANCHOR"),
        ([first, second, second], "FOLLOWUP_PHASE"),
    ):
        with pytest.raises(ValueError, match=reason):
            c.request(*x.args, **dict(x.options, review=dict(review, refs=refs)))
    root, pin, record = register(x)
    path = x.case.root / "series-0" / "review.json"
    old = path.read_bytes()
    path.unlink()
    with pytest.raises(FileNotFoundError):
        supervisor._recheck(record)
    assert not path.exists()
    assert supervisor._schedule(root, pin) == record
    h.ctl.save(path, old)
    source = x.case.root / "series-1" / "slot-5" / "source.json"
    old = source.read_bytes()
    source.unlink()
    with pytest.raises(ValueError, match="ANCHOR"):
        c.current(record)
    assert not source.exists()
    h.ctl.save(source, old)
    for p in record["continuation"]["revocations"]:
        revoked = Path(p)
        revoked.touch()
        with pytest.raises(ValueError, match="REVOKED"):
            c.current(record)
        revoked.unlink()
    with monkeypatch.context() as mp:
        mp.setattr(h, "journal", lambda: "0" * 64)
        with pytest.raises(ValueError, match="JOURNAL_CHANGED"):
            supervisor._recheck(record)
    assert list(root.iterdir()) == [root / "schedule.json"]
    assert not x.case.job.launch.actions


def test_changes_before_handoff(tmp_path, monkeypatch):
    x = sel.scenario(tmp_path, monkeypatch)
    root, pin, record = register(x)
    trust = record["trust"]
    args = dict(anchors=trust["keys"], preview_pin=x.case.pin, schedule_pin=pin)
    stamp = trust["batch"]["opens"]
    monkeypatch.setattr(service, "confirm", lambda *args, active: 123 if active else None)
    monkeypatch.setattr(a.scope, "enrolled", lambda rev: trust)
    simulated_receiver(monkeypatch, trust, sel.clock)
    revoked = Path(record["continuation"]["revocations"][-1])
    with supervisor._lease(root, pin) as (owner, key):
        supervisor._publish(record, owner, key, sel.clock)
        revoked.touch()
        with pytest.raises(ValueError, match="REVOKED"):
            supervisor.ready(trust, **args)
        revoked.unlink()
        assert not (root / "ready.json").exists()
        supervisor.ready(trust, **args)
        simulated_receiver(monkeypatch, trust, stamp)
        supervisor._publish(record, owner, key, stamp - 90)
        with pytest.raises(ValueError, match="GUARD"):
            supervisor.handoff(trust, **args)
        supervisor._publish(record, owner, key, stamp)
        with monkeypatch.context() as mp:
            mp.setattr(service, "confirm", lambda *a, **kw: 124)
            with pytest.raises(ValueError, match="POLL"):
                supervisor.handoff(trust, **args)
        with monkeypatch.context() as mp:

            def cancel(*a, **kw):
                revoked.touch()
                return 123

            mp.setattr(service, "confirm", cancel)
            with pytest.raises(ValueError, match="REVOKED"):
                supervisor.handoff(trust, **args)
            with pytest.raises(ValueError, match="REVOKED"):
                c.dispatch(trust, pin)
            revoked.unlink()
        with monkeypatch.context() as mp:
            select = a.manual.host.selection

            def changed(run, lane, sources):
                cfg = select(run, lane, sources)
                return dict(cfg, changed=True) if lane == 5 else cfg

            mp.setattr(a.manual.host, "selection", changed)
            with pytest.raises(ValueError, match="SELECTION_CHANGED"):
                supervisor.handoff(trust, **args)
        with monkeypatch.context() as mp:
            late = trust["batch"]["expires"] - 1
            mp.setattr(h, "time", lambda: late)
            supervisor._publish(record, owner, key, late)
            with pytest.raises(ValueError, match="SERIES_WINDOW"):
                supervisor.handoff(trust, **args)
    assert not (root / "handoff.json").exists()
    assert h.journal() == x.options["journal_pin"]
    assert not x.case.job.launch.actions
