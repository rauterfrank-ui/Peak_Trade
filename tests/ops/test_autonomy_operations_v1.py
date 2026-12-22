"""Operational acceptance with private, synthetic research stores only."""

import json
from types import SimpleNamespace
import pytest

from scripts.ops.autonomy_control_v1 import pruefung
from tests.ops import test_double_play_study_paper_v1 as fixture


@pytest.fixture
def bound(tmp_path, monkeypatch):
    s = fixture.SignedSeries(tmp_path, monkeypatch)
    run = fixture.study.prior.Run(monkeypatch, fixture.study.native.proof.__wrapped__())
    run.shadow()
    run.account()
    s.start(run)
    run.clock[0] = 301
    assert s.tick()["step"] == "SHADOW_BIND"
    run.clock[0] = s.ack["task"]["start_ns"] // 10**9 + 1
    folder = tmp_path / "mail"
    for name in ("selection", "RECEIVE", "VERIFY"):
        (folder / name).mkdir(parents=True)
    c = SimpleNamespace(
        cfg=dict(timeout=3, requests=str(folder), revision=s.rule["revision"]),
        key=s.key,
        root=s.root,
        p=s.p,
        directory=s.d,
    )
    return s, c, run


def test_reviewer_lost_receipt(bound):
    s, c, run = bound
    bridge = pruefung.Bridge(c)
    bridge.request("selection", s.head, dict(study=s.key))
    sample = fixture.sealed(
        dict(
            study=s.key,
            rule=s.p["rule"],
            producer=s.p["producer"],
            parent=s.head,
            known_ns=run.clock[0] * 10**9,
            data={},
        )
    )
    assert bridge.supply_once(lambda *a: sample, s.sign("producer")) == "PUBLISHED"
    initial = bridge.review_once(s.sign("reviewer"))
    file = s.d.owner / "events" / (s.head + ".json")
    original = file.read_bytes()
    for reviewer in (bridge, pruefung.Bridge(c)):
        file.unlink()
        run.clock[0] += 1
        assert reviewer.review_once(lambda _: pytest.fail("second signature")) == initial
        assert file.is_file() and file.read_bytes() == original
    file.write_text("{}")
    with pytest.raises((KeyError, ValueError)):
        reviewer.review_once(s.sign("reviewer"))
    assert json.loads(file.read_bytes()) == {}


def test_contract_refresh_expiry_and_independent_anchor(bound):
    from pathlib import Path
    from scripts.ops.autonomy_control_v1 import deckung

    s, c, run = bound
    folder = Path(c.cfg["requests"]) / "renewal"
    folder.mkdir()
    ns = 10**9
    now = run.clock[0] * ns
    ops = c.cfg["operations"] = dict(renew_before_s=60, checkpoint_age_s=120)

    def anchor(at, expires, role="assessor"):
        return s.d.wrap(
            "checkpoints",
            s.key,
            dict(study=s.key, digest=s.latest, at_ns=at, expires_ns=expires),
            s.sign(role),
        )

    packet = anchor(now, now + 50 * ns)
    c.checkpoint_packet = lambda key: packet
    c.directory.checkpoint = lambda key: deckung.checkpoint(
        c.directory, key, packet, ops, run.clock[0] * ns
    )
    for _ in range(2):
        assert set(deckung.refresh(c, now)) == {"CHECKPOINT"}
    assert len(list(folder.iterdir())) == 1
    run.clock[0] += 50
    with pytest.raises(ValueError, match="CHECKPOINT_STALE"):
        deckung.refresh(c, now + 50 * ns)
    assert len(list(folder.iterdir())) == 2
    packet = anchor(now + 50 * ns, now + 180 * ns)
    assert "CHECKPOINT" not in deckung.refresh(c, now + 50 * ns)
    with pytest.raises(ValueError):
        anchor(now, now + 60 * ns, "producer")
    status = dict(s.status, state="REVOKED", known_ns=now + 50 * ns)
    s.issue("status", s.key, status)
    s.latest = fixture.digest(status)
    packet = anchor(now + 50 * ns, now + 180 * ns)
    with pytest.raises(ValueError, match="REVOCATION"):
        deckung.refresh(c, now + 50 * ns)


def test_shared_budget_across_reopen_and_pressure(tmp_path, monkeypatch):
    from scripts.ops.autonomy_control_v1 import ressourcen
    from src.experiments.double_play_comparison_lock_v1 import digest
    from copy import copy

    names = (
        "root",
        "requests",
        "inbox",
        "owner",
        "checkpoints",
        "receiver",
        "learning_store",
        "budget",
    )
    cfg = {}
    for name in names:
        (tmp_path / name).mkdir(mode=0o700)
        cfg[name] = str(tmp_path / name)
    cfg["operations"] = dict(budget=cfg.pop("budget"), bytes_per_block=dict.fromkeys(names, 100))
    c = SimpleNamespace(
        directory=SimpleNamespace(receiver=tmp_path / "receiver"),
        cfg=cfg,
        key=digest("first"),
        p=dict(request=dict(windows=[{}, {}])),
        snapshot=lambda: dict(step="REGISTER"),
    )
    other = copy(c)
    other.key = digest("second")
    costs = []

    def capacity(folder, *, planned):
        costs.append(planned)
        return dict(
            status="STOP" if planned > 3000 else "OK",
            memory_pressure="NORMAL",
            load_per_cpu=[0, 0],
            cpu_busy=False,
        )

    monkeypatch.setattr(ressourcen.store, "capacity", capacity)
    assert ressourcen.inspect(c, commit=True) == ressourcen.inspect(copy(c), commit=True) == "OK"
    assert ressourcen.inspect(other, commit=True) == "STORAGE_STOP"
    assert costs == [1600, 1600, 3200]
    with pytest.raises(ValueError, match="STUDY_ACTIVE"):
        ressourcen.inspect(c, commit=True, release=True)
    c.snapshot = lambda: dict(step="STOP")
    assert ressourcen.inspect(c, commit=True, release=True) == "RELEASED"
    assert ressourcen.inspect(other, commit=True) == "OK"
    monkeypatch.setattr(
        ressourcen.store,
        "capacity",
        lambda *a, **k: dict(status="WARN", memory_pressure="NORMAL", load_per_cpu=None),
    )
    with pytest.raises(ValueError, match="HOST_BUSY"):
        ressourcen.admit(other)
    ledger = tmp_path / "budget" / "allocations.json"
    assert set(json.loads(ledger.read_bytes())) == {other.key}
    ledger.write_text("invalid")
    with pytest.raises(ValueError):
        ressourcen.admit(other)
    assert ledger.read_text() == "invalid"


def test_full_duration_calendar_and_late_delivery():
    from scripts.ops.autonomy_control_v1 import termine
    from scripts.ops.scheduled_test_slots_v1.journal import Run
    from src.experiments.double_play_comparison_lock_v1 import digest

    ns = 10**9
    ops = dict(delivery_s=300, preparation_s=60, max_age_s=3600)
    origin = 16 * 3600 + 23 * 60

    def window(i):
        start = origin + i * 86400
        return dict(
            start_ns=(start - 10) * ns,
            end_ns=(start + 8100) * ns,
            data=digest(i),
            groups=[digest([i])],
        )

    windows = [window(i) for i in range(62)]
    p = dict(
        request=dict(issued_ns=ns, expiry_ns=64 * 86400 * ns, windows=windows[1::2], embargo_ns=ns),
        calendar=[
            dict(
                shadow=windows[i - 1],
                funding_due=origin + i * 86400 + 1800,
                end=origin + i * 86400 + 6500,
            )
            for i in range(1, 62, 2)
        ],
    )
    schedule = termine.calendar(p, ops)
    assert len({item["first_ns"] for item in schedule}) == 62
    c = SimpleNamespace(cfg=dict(operations=ops), schedule=schedule)
    run = Run(102, "a" * 40, origin + 86400 + 200, 1)
    task = dict(slot=5, block=0)
    assert termine.check_run(c, task, run, (run.created + 2) * ns, run.created + 3600)
    assert not termine.check_run(c, task, run, (run.created + 715) * ns, run.created + 3600)
    with pytest.raises(ValueError, match="STUDY_HOST_AGE"):
        termine.check_run(c, task, run, run.created * ns, run.created + 100)
    p["calendar"][0]["funding_due"] = origin + 86400 + 360
    with pytest.raises(ValueError, match="STUDY_NO_DELIVERY"):
        termine.calendar(p, ops)


def test_remote_outage_collects_existing_work_only(tmp_path, monkeypatch):
    from contextlib import nullcontext
    from scripts.ops.scheduled_test_slots_v1 import __main__ as poll
    from scripts.ops.autonomy_control_v1 import steuerung, studien

    pool = object.__new__(poll.BackgroundSlots)
    monkeypatch.setattr(poll.manual, "BASE", tmp_path)
    monkeypatch.setattr(steuerung, "work_section", lambda *a, **kw: nullcontext())
    actions = []
    campaign = SimpleNamespace(cfg={"operations": {}}, progress=lambda **kw: actions.append(kw))
    monkeypatch.setattr(studien, "enrollment", lambda *a: campaign)
    monkeypatch.setattr(poll, "clean_revision", lambda rev: None)

    def outage(rev):
        raise TimeoutError

    monkeypatch.setattr(poll, "_deliveries", outage)
    q = SimpleNamespace(root=tmp_path / "receiver", sweep=lambda: actions.append("sweep"))
    with pytest.raises(TimeoutError):
        poll.poll(q, "a" * 40, workers=pool)
    assert actions == [dict(recovery=True)]

    def mismatch(rev):
        raise ValueError("MAIN_REVISION_MISMATCH")

    monkeypatch.setattr(poll, "_deliveries", mismatch)
    with pytest.raises(ValueError, match="MAIN_REVISION_MISMATCH"):
        poll.poll(q, "a" * 40, workers=pool)
    assert actions[-1] == "sweep" and len(actions) == 2


def test_role_restart_budget_stop_and_cold_read(tmp_path, monkeypatch):
    from scripts.ops.autonomy_control_v1 import betrieb

    c = SimpleNamespace(
        directory=SimpleNamespace(owner=tmp_path), cfg=dict(revision="a" * 40), key="a" * 64
    )
    waits = []
    stop = SimpleNamespace(is_set=lambda: False, wait=lambda seconds: waits.append(seconds))

    def lost(*a, **kw):
        raise OSError("transient")

    monkeypatch.setattr(pruefung, "serve", lost)

    def run(role, allowed=True):
        return betrieb.supervise_role(c, role, lambda *_: None, lambda *a: allowed, stop)

    assert run("reviewer") == run("reviewer") == "RESTART_LIMIT"
    assert waits == [2, 4]
    with pytest.raises(ValueError, match="ROLE_PAUSED"):
        run("producer", False)

    def invalid(*a, **kw):
        raise ValueError("STUDY_TRUST_REVOCATION")

    monkeypatch.setattr(pruefung, "serve_producer", invalid)
    with pytest.raises(ValueError, match="REVOCATION"):
        run("producer")
    assert waits == [2, 4]


def test_paper_setup_is_inert_and_tamper_evident(tmp_path, monkeypatch):
    from scripts.ops.autonomy_control_v1 import betrieb, steuerung as ctl
    import plistlib

    rev = "d" * 40
    folder = tmp_path / "package"
    folder.mkdir()
    ctl_dir = tmp_path / "ctrl"
    ctl_dir.mkdir()
    monkeypatch.setattr(ctl, "receiver", tmp_path / "testhome")
    monkeypatch.setattr(ctl, "agents", tmp_path / "agents")
    monkeypatch.setattr(ctl, "paused", lambda: True)
    items = dict.fromkeys(ctl.names, b"synthetic")
    items["active-slots.json"] = json.dumps(dict(revision=rev, slots=[1, 2, 4, 5])).encode()
    items[ctl.labels[0] + ".plist"] = plistlib.dumps(
        dict(EnvironmentVariables=dict(PEAK_TRADE_PAPER_ONLY="1"))
    )
    for name, value in items.items():
        ctl.save(folder / name, value)

    def command(*args, **kw):
        assert args[0] in ("git", "./scripts/pt")
        return rev if "rev-parse" in args else ""

    monkeypatch.setattr(ctl, "command", command)
    monkeypatch.setattr(ctl, "validate", lambda *a: items)
    dest = tmp_path / "inert"
    plan = betrieb.stage(folder, rev, ctl.fingerprint(items), ctl_dir, dest)
    assert plan["stopped"] and ctl.labels[3] not in plan["roles"] and len(plan["roles"]) == 6
    assert all(r["action"] == "MISSING" for r in plan["files"])
    assert not ctl.receiver.exists() and not ctl.agents.exists()
    assert not (dest / "enabled.json").exists()
    with pytest.raises(ValueError, match="SETUP_DESTINATION"):
        betrieb.stage(folder, rev, ctl.fingerprint(items), ctl_dir, dest)
    ctl.save(folder / "receiver_host.py", b"changed")
    with pytest.raises(ValueError, match="RELEASE_DIGEST"):
        betrieb.stage(folder, rev, ctl.fingerprint(items), ctl_dir, tmp_path / "other")


def test_supervised_producer_stops_before_signature(tmp_path, monkeypatch):
    from threading import Event
    from scripts.ops.autonomy_control_v1 import betrieb

    c = SimpleNamespace(
        directory=SimpleNamespace(owner=tmp_path, identity="x"),
        cfg=dict(revision="a" * 40),
        key="a" * 64,
    )
    calls = []
    stop = Event()

    def entry(campaign, source, sign, guard, **kwargs):
        assert source is None and not guard.is_set()
        with pytest.raises(ValueError, match="ROLE_SCOPE"):
            sign(dict(group="reviews", trust="x"))
        sign(dict(group="producer_health", trust="x"))
        stop.set()
        sign(dict(group="producer_health", trust="x"))

    monkeypatch.setattr(pruefung, "serve_producer", entry)
    with pytest.raises(ValueError, match="ROLE_PAUSED"):
        betrieb.supervise_role(c, "producer", calls.append, lambda *a: True, stop)
    assert len(calls) == 1


def test_overdue_even_with_recent_pulse(bound):
    from pathlib import Path

    s, c, run = bound
    b = pruefung.Bridge(c)
    b.pulse("producer", s.sign("producer"))
    b.pulse("reviewer", s.sign("reviewer"))
    b.notify("RECEIVE", s.head)
    now = run.clock[0] * 10**9
    import os

    target = next((Path(c.cfg["requests"]) / "RECEIVE").iterdir())
    os.utime(target, ns=(now, now))
    assert not b.alerts(now + 4 * 10**9)
    assert b.overdue(s.ack, now + 4 * 10**9) == {"STUDY_RECEIPT_MISSING"}


def test_diagnostic_redaction_and_action():
    from src.experiments.double_play_study_paper_v1 import diagnosis

    assert diagnosis(ValueError("PEER_TIMEOUT"), "HOLD")["remedy"] == "VERIFY_PEERS"
    assert diagnosis(ValueError("STUDY_TRUST_REVOCATION"), "END")["remedy"] == "RECHECK_COVERAGE"
    assert diagnosis(ValueError("private message"), "END")["code"] == "OBSERVATION_ERROR"


def test_release_binding_and_local_stop(tmp_path, monkeypatch, bound):
    """Cold entry through the installed receiver contract, entirely in scratch space."""
    import sqlite3
    from contextlib import closing
    from pathlib import Path
    from scripts.ops.autonomy_control_v1 import studien, termine, betrieb, steuerung as ctl
    from scripts.ops.scheduled_test_slots_v1 import journal

    s, c, run = bound
    ns = 10**9
    for field, value in (("DURATION", 69), ("UTC", 13 * ns), ("DAY", 100 * ns)):
        monkeypatch.setattr(termine, field, value)
    for name in ("producer", "frame", "signatures", "completion", "shadow", "renewal"):
        (Path(c.cfg["requests"]) / name).mkdir()
    budget = tmp_path / "shared"
    budget.mkdir(mode=0o700)
    cp = tmp_path / "verify"
    cp.mkdir()
    ctl.dump(
        cp / (c.key + ".json"),
        s.d.wrap(
            "checkpoints",
            c.key,
            dict(study=c.key, digest=s.latest, at_ns=295 * ns, expires_ns=500 * ns),
            s.sign("assessor"),
        ),
    )
    cfg = dict(
        c.cfg,
        authority="NONE",
        measurement_from_ns=1,
        keys=s.d.keys,
        program=c.key,
        owner=str(s.d.owner),
        inbox=str(s.d.inbox),
        root=str(s.root),
        checkpoints=str(cp),
        operations=dict(
            max_age_s=60,
            checkpoint_age_s=400,
            renew_before_s=10,
            delivery_s=1,
            preparation_s=1,
            budget=str(budget),
            bytes_per_block=dict.fromkeys(
                ("root", "receiver", "requests", "owner", "inbox", "checkpoints", "budget"), 100000
            ),
        ),
    )
    manifest = tmp_path / "settings.json"
    ctl.dump(manifest, cfg)
    monkeypatch.setattr(ctl, "receiver", s.d.receiver.parent)
    monkeypatch.setattr(ctl, "learning", tmp_path / "learn")
    monkeypatch.setattr(ctl, "directory", tmp_path / "local")
    monkeypatch.setattr(ctl, "agents", tmp_path / "local-agents")
    monkeypatch.setattr(ctl.time, "time", lambda: run.clock[0])
    ctl.directory.mkdir()
    ctl.agents.mkdir()
    rev = c.cfg["revision"]
    package = tmp_path / "package"
    package.mkdir()
    for name in ctl.names:
        ctl.save(package / name, b"isolated fixture")
    ctl.dump(package / "active-slots.json", dict(revision=rev, slots=[4, 5]))
    for name, path in ctl.files().items():
        ctl.save(path, ctl.private(package / name))
    binding = dict(path=str(manifest), digest=ctl.sha(manifest.read_bytes()))
    item = dict(
        path=str(package),
        digest=ctl.fingerprint(ctl.payload(package)),
        paper_only=True,
        study=binding,
    )
    ctl.dump(
        ctl.directory / "enabled.json",
        dict(scope="LOCAL_SCHEDULED_TEST_SERVICES_V1", expires=500, releases={rev: item}),
    )
    q = journal.Journal(s.d.receiver)
    with closing(sqlite3.connect(q.db)) as db:
        db.executescript(journal.SCHEMA)
        db.execute("INSERT INTO host VALUES(?,?,?)", (str(q.root), 285, 60))
        db.commit()
    with monkeypatch.context() as local:
        from src.experiments import double_play_study_store_v1 as store

        local.setattr(store, "_load", lambda: [0, 0, 0])
        actual = studien.enrollment(q, rev)
        assert actual.snapshot()["head"] == s.head
        with pytest.raises(ValueError, match="PEER_UNAVAILABLE"):
            betrieb.ready(actual)
        for role in ("producer", "reviewer"):
            pruefung.Bridge(actual).pulse(role, s.sign(role))
        betrieb.ready(actual)
        assert set(json.loads((budget / "allocations.json").read_bytes())) == {s.key}
        assert studien.enrollment(q, rev).snapshot() == actual.snapshot()
        ctl.dump(ctl.receiver / "PAUSE", {})
        with pytest.raises(ValueError, match="STUDY_RELEASE"):
            studien.enrollment(q, rev)
        (ctl.receiver / "PAUSE").unlink()
        # No delivery while coverage is missing. At expiry the bound study must
        # record a gap once instead of waiting forever for an expired status.
        checkpoint = cp / (s.key + ".json")
        checkpoint.unlink()
        with pytest.raises(FileNotFoundError):
            actual.progress()
        assert actual.snapshot()["head"] == s.head
        run.clock[0] = actual.snapshot()["task"]["end_ns"] // ns
        stopped = actual.progress()
        assert stopped["step"] == "STOP" and stopped["action"].startswith("INVALID_")
        assert studien.enrollment(q, rev).progress()["head"] == stopped["head"]
        assert not json.loads((budget / "allocations.json").read_bytes())
        ctl.dump(manifest, dict(cfg, measurement_from_ns=2))
        with pytest.raises(ValueError, match="STUDY_MANIFEST"):
            studien.enrollment(q, rev)


def test_same_host_ledger_contention(tmp_path, monkeypatch):
    import fcntl
    import os
    from scripts.ops.autonomy_control_v1 import ressourcen
    from src.experiments.double_play_comparison_lock_v1 import digest

    c = SimpleNamespace(key=digest("competing"))
    monkeypatch.setattr(ressourcen, "proposal", lambda _: (tmp_path, {}, {}))
    fd = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        assert ressourcen.inspect(c, commit=True) == "BUDGET_BUSY"
        assert not (tmp_path / "allocations.json").exists()
    finally:
        os.close(fd)


def test_reviewer_does_not_restore_after_revocation(bound):
    s, c, run = bound
    b = pruefung.Bridge(c)
    b.request("selection", s.head, dict(study=s.key))
    sample = fixture.sealed(
        dict(
            study=s.key,
            rule=s.p["rule"],
            producer=s.p["producer"],
            parent=s.head,
            known_ns=run.clock[0] * 10**9,
            data={},
        )
    )
    b.supply_once(lambda *a: sample, s.sign("producer"))
    b.review_once(s.sign("reviewer"))
    file = s.d.owner / "events" / (s.head + ".json")
    file.unlink()
    status = dict(s.status, state="REVOKED", known_ns=run.clock[0] * 10**9)
    s.issue("status", s.key, status)
    s.latest = fixture.digest(status)
    with pytest.raises(ValueError, match="REVOCATION"):
        b.review_once(s.sign("reviewer"))
    assert not file.exists()
