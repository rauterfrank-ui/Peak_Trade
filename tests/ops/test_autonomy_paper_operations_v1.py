import json
from datetime import datetime, timezone
from types import SimpleNamespace
import plistlib
import pytest
from scripts.ops.autonomy_control_v1 import steuerung as ctl, aufsicht
from scripts.ops.scheduled_test_slots_v1 import __main__ as receiver, journal


# The runner must enforce the real write boundary against a private offline account.
pytestmark = pytest.mark.usefixtures("n1_path_reservation")


def test_paper_only_restart_and_no_missing_plan_fallback(tmp_path, monkeypatch):
    rev = "d" * 40
    root = tmp_path / "receiver"
    root.mkdir()
    monkeypatch.setattr(receiver.manual, "BASE", tmp_path)
    (tmp_path / "autonomy-v1").mkdir()

    def choose():
        return receiver.requested_slots(SimpleNamespace(root=root), SimpleNamespace(sha=rev))

    assert choose() == [1, 2, 3, 4, 5]
    (tmp_path / "autonomy-v1/enabled.json").touch()
    with pytest.raises(ValueError, match="PLAN_MISSING"):
        choose()
    chosen = [1, 2, 4, 5]
    ctl.dump(
        root / "active-slots.json", dict(revision=rev, assignments=journal.assignments(chosen))
    )
    assert choose() == choose() == chosen
    item = dict(path=str(tmp_path), paper_only=True)
    data = {"active-slots.json": (root / "active-slots.json").read_bytes()}
    mgr = ctl.Launch()
    regular = {"active-slots.json": json.dumps(dict(revision=rev, slots=[1, 2, 3, 4, 5]))}
    mgr.configure(dict(path=str(tmp_path)), regular, rev)
    assert ctl.labels[3] in mgr.active
    with pytest.raises(ValueError, match="PAPER_PLAN"):
        mgr.configure(item, regular, rev)
    mgr.configure(item, data, rev)
    calls = []
    monkeypatch.setattr(ctl, "command", lambda *a: calls.append(str(a)))
    monkeypatch.setattr(ctl, "receiver", tmp_path)
    monkeypatch.setattr(ctl, "learning", tmp_path)
    mgr.start(check_release=lambda: None)
    assert len(calls) == 4 and "testnet" not in repr(calls)
    with pytest.raises(ValueError, match="PLAN"):
        mgr.configure(item, data, "c" * 40)
    with pytest.raises(ValueError, match="PAPER_PLAN"):
        mgr.configure(item, {"active-slots.json": json.dumps(dict(revision=rev, slots=[3]))}, rev)


def test_paper_health_and_hanging_interval_worker(tmp_path, monkeypatch):
    now = 10000
    rev = "a" * 40
    monkeypatch.setattr(ctl.time, "time", lambda: now)
    monkeypatch.setattr(ctl, "receiver", tmp_path)
    monkeypatch.setattr(ctl, "processing_status", lambda *a, **kw: "NO_CURRENT_WORK")
    m = ctl.Launch()
    m.active = ctl.labels[:3] + ctl.labels[-1:]
    m.monitor = tmp_path
    jobs = {l: str(i + 1) for i, l in enumerate(m.active)}
    jobs[ctl.labels[-1]] = "-"
    m.listing = lambda: jobs
    m.bound = lambda l: True
    utc = datetime.fromtimestamp(now, timezone.utc).isoformat()
    ctl.dump(tmp_path / "status.json", dict(pid=1, state="POLL_OK", revision=rev, utc=utc))
    assert not m.health(rev)
    ctl.dump(
        tmp_path / "Lieferstatus.json",
        dict(
            utc=utc,
            revision=rev,
            pid=8,
            days={str(i): {} for i in range(31)},
            authority="NONE",
            scope="RECEIVER_AND_DELIVERY_ONLY",
            attention=[],
        ),
    )
    assert m.health(rev)
    jobs[ctl.labels[-1]] = "9"
    ctl.dump(tmp_path / "Kontrolllauf.json", dict(pid=9, start=now - 260, revision=rev))
    assert not m.health(rev) and m.delivery == "DELIVERY_STALLED"
    assert ctl.delivery_health(tmp_path, rev, "-", now + 600) == "DELIVERY_STALE"
    assert ctl.delivery_health(tmp_path, rev, "-", now - 10) == "DELIVERY_STALE"


def test_watchdog_recovers_lost_ack_and_reports_boot(tmp_path, monkeypatch):
    monkeypatch.setattr(ctl, "directory", tmp_path)
    monkeypatch.setattr(ctl, "paused", lambda: False)
    monkeypatch.setattr(ctl, "boot_session", lambda: "new")
    ctl.dump(tmp_path / "status.json", dict(boot="prior", at=100, status="ACCEPTED"))
    assert "CONTROLLER_STALE" in aufsicht.collect(100)
    assert all(
        plistlib.loads(data)["StartInterval"] == 60 for _, data in aufsicht.templates(tmp_path)
    )
    box = tmp_path / "inbox"
    box.mkdir()

    def send(event):
        return aufsicht.receive(box, event)

    def broken(event):
        send(event)
        raise TimeoutError

    with pytest.raises(TimeoutError):
        aufsicht.notify(tmp_path, ["A"], broken)
    for issues in (["A"], ["A"], [], []):
        aufsicht.notify(tmp_path, issues, send)
    assert sorted(json.loads(f.read_text())["kind"] for f in box.iterdir()) == ["CLEAR", "WARNING"]


def test_calendar_genuine_identifiers_restart_replacement_and_no_reuse(tmp_path, monkeypatch):
    from scripts.ops.autonomy_control_v1 import studien
    from scripts.ops.scheduled_test_slots_v1 import host

    ns = 10**9
    start = 100000
    monkeypatch.setattr(journal.time, "time", lambda: start - 1)
    original = journal.Journal(tmp_path / "receiver")
    original.initialize(3600)
    rev = "d" * 40
    ctl.dump(original.root / "active-slots.json", dict(revision=rev, slots=[4, 5]))
    s = studien.Campaign.__new__(studien.Campaign)
    s.key = "c" * 64
    s.cfg = dict(revision=rev)
    monkeypatch.setattr(studien, "enrollment", lambda *a: s)

    def w(t):
        return dict(start_ns=t * ns, end_ns=(t + 7500) * ns)

    s.p = dict(
        request=dict(windows=[w(start + 9000)]),
        calendar=[dict(shadow=w(start), funding_due=start + 13000, end=start + 16200)],
    )

    def ack(slot, t):
        return dict(
            task=dict(
                step="SHADOW_BIND" if slot == 4 else "PAPER_BIND",
                slot=slot,
                block=0,
                window=w(t),
                due=True,
            )
        )

    def run(i, t):
        return journal.Run(i, rev, t, 1)

    def choose(i, t, slot=4):
        return s.choose(ack(slot, t), run(i, t), (t + 5) * ns, t + 3600)

    a = run(101, start)
    monkeypatch.setattr(journal.time, "time", lambda: start + 5)
    assert s.choose(ack(4, start), run(100, start - 3600), start * ns, start) is None
    r = choose(101, start)
    assert original.enqueue(a, requested=[4], study=r)
    q = journal.Journal(original.root)
    assert q.enqueue(a, requested=[4], study=r) is False
    host._recovery_guard(q, a, q.plan(a))
    assert q.enqueue(run(102, start), requested=[4], study=choose(102, start)) is None
    assert studien.reservation(q, a) == r
    with pytest.raises(ValueError, match="STUDY_REUSE_RUN"):
        q.enqueue(a, requested=[5], study=dict(r, slot=5))
    monkeypatch.setattr(journal.time, "time", lambda: start + 9005)
    b = run(103, start + 9000)
    assert q.enqueue(b, requested=[5], study=choose(103, start + 9000, 5))
    assert q.plan(a)["requested"] == [4] and q.plan(b)["requested"] == [5]
    assert q.plan(b)["state"] == "NOT_REQUESTED"
    with pytest.raises(ValueError, match="STUDY_FUNDING"):
        s.p["calendar"][0]["funding_due"] = start + 8999
        choose(104, start + 9000, 5)


@pytest.mark.parametrize("automatic", [False, True, "archive", "clock"])
def test_registered_campaign_cold_reviewer_through_paper(
    tmp_path, monkeypatch, automatic, n1_path_reservation
):
    import os
    import sys

    if os.environ.get("GITHUB_ACTIONS") == "true":
        monkeypatch.setenv("PT_RUNTIME_MODE", "provisioned")
        monkeypatch.setenv("PT_PROVISIONED_PYTHON", sys.executable)

    from concurrent.futures import ThreadPoolExecutor
    from contextlib import ExitStack
    from threading import Event
    import time

    stop = Event()
    jobs = []
    from tests.ops import test_double_play_study_paper_v1 as fixture
    from scripts.ops.autonomy_control_v1 import studien, pruefung

    proof = fixture.study.proof.__wrapped__()

    class Sample(fixture.SignedSeries):
        def enroll(self):
            if automatic in ("archive", "clock"):
                from src.experiments import double_play_study_originals_v2 as originals

                self.p["originals"] = dict(
                    schema=originals.VERSION,
                    market=originals.market.VERSION,
                    events=4,
                    captures=5,
                    capture_bytes=131072,
                    packet_bytes=65536,
                )
                # The miniature TEST archive has no venue identity. Only its role transport
                # is exercised here. Real ranked inputs have dedicated cross-owner tests.
                monkeypatch.setattr(
                    originals, "assignment", lambda cfg, s, *a: fixture.digest([cfg, s])
                )
                monkeypatch.setattr(originals, "require_market", lambda snap, ref, selection: None)
            super().enroll()
            cp = tmp_path / "checkpoint"
            cp.mkdir()
            ctl.dump(cp / (self.key + ".json"), dict(digest=self.latest))
            requests = tmp_path / "mail"
            requests.mkdir()
            for group in (
                "shadow",
                "selection",
                "RECEIVE",
                "VERIFY",
                "producer",
                "signatures",
                "frame",
                "completion",
            ):
                (requests / group).mkdir()
            cfg = dict(
                root=str(self.root),
                program=self.key,
                owner=str(self.d.owner),
                inbox=str(self.d.inbox),
                keys=self.d.keys,
                checkpoints=str(cp),
                revision=self.rule["revision"],
                timeout=3,
                selection_wait=3 if automatic else 0,
                requests=str(requests),
            )
            if automatic in ("archive", "clock"):
                from scripts.ops.autonomy_control_v1 import termine

                for field, value in (("DURATION", 69), ("UTC", 13 * 10**9), ("DAY", 100 * 10**9)):
                    monkeypatch.setattr(termine, field, value)
                (requests / "renewal").mkdir()
                budget = tmp_path / "budget"
                budget.mkdir(mode=0o700)
                cfg.update(
                    authority="NONE",
                    measurement_from_ns=1,
                    operations=dict(
                        budget=str(budget),
                        delivery_s=1,
                        preparation_s=1,
                        max_age_s=3600,
                        checkpoint_age_s=400,
                        renew_before_s=10,
                        bytes_per_block=dict.fromkeys(
                            (
                                "budget",
                                "receiver",
                                "root",
                                "owner",
                                "inbox",
                                "requests",
                                "checkpoints",
                            ),
                            100000,
                        ),
                    ),
                )
                ctl.dump(
                    cp / (self.key + ".json"),
                    self.d.wrap(
                        "checkpoints",
                        self.key,
                        dict(
                            study=self.key,
                            digest=self.latest,
                            at_ns=295 * 10**9,
                            expires_ns=500 * 10**9,
                        ),
                        self.sign("assessor"),
                    ),
                )
            if automatic == "clock":
                cfg["operations"]["signal"] = "study_clock_v1"
                self.deliveries = {}

                def clock_run(slot):
                    from scripts.ops.autonomy_control_v1 import forschungszeit

                    now = fixture.study.c.registration.time_ns()
                    with monkeypatch.context() as tick:
                        tick.setattr(journal.time, "time", lambda: now / 10**9)
                        tick.setattr(journal.time, "time_ns", lambda: now)
                        run = forschungszeit.issue(
                            q, self.campaign, self.campaign.snapshot(), cfg["revision"]
                        )
                        assert run and run.research and q.plan(run)["requested"] == [slot]
                        self.deliveries[slot] = run
                        return run

                self.clock_run = clock_run
            self.campaign = studien.Campaign(cfg, self.d.receiver)
            self.bridge = pruefung.Bridge(self.campaign)
            self.d = self.campaign.directory
            self.exchange = fixture.peer.Exchange(self.d, self.sign("producer"), self.notify, 3)
            self.steps = []
            import sqlite3

            q = journal.Journal(self.d.receiver)
            with sqlite3.connect(q.db) as db:
                db.executescript(journal.SCHEMA)
                db.execute("INSERT INTO host VALUES(?,?,?)", (str(q.root), 285, 3600))
            ctl.dump(
                q.root / "active-slots.json",
                dict(revision=self.rule["revision"], slots=[1, 2, 4, 5]),
            )
            if automatic in ("archive", "clock"):
                from scripts.ops.autonomy_control_v1 import betrieb

                assert len(self.campaign.schedule) == 62
                assert betrieb.validate(self.campaign)["bytes"]
            monkeypatch.setattr(studien, "enrollment", lambda *a: self.campaign)
            # Scale down the regular duration for the existing synthetic 200-second block.
            monkeypatch.setattr(studien, "DURATION", 69)
            if automatic:
                from scripts.ops.autonomy_control_v1 import originale

                independent = originale.Archive(self.campaign)

                def delegate(kind, head, value):
                    if automatic in ("archive", "clock"):
                        # Independent fixture observations, no proposed Paper values.
                        if kind == "frame":
                            snap = fixture.paper.sources.capture(self.d.receiver, self.last_ref)
                            data = dict(
                                ref=self.last_ref,
                                model=dict(
                                    self.frame,
                                    source=fixture.digest([self.last_ref, snap["hashes"]]),
                                ),
                            )
                            session = self.last_ref["session"]
                        elif kind == "producer":
                            return independent(kind, head, value)
                        else:
                            original = getattr(self, "ready", None)
                            if not original or original["body"]["parent"] != head:
                                return None
                            data = original["body"]["data"]
                            session = (
                                data["selection"]["body"]["session"]
                                if kind == "selection"
                                else self.campaign.snapshot()["context"]["selection"]["body"][
                                    "session"
                                ]
                            )
                        originale.publish(
                            self.campaign,
                            head,
                            kind,
                            session,
                            data,
                            fixture.study.c.registration.time_ns(),
                            self.sign("producer"),
                            assignment=value["config"] if kind == "selection" else None,
                        )
                        return independent(kind, head, value)
                    if kind == "producer":
                        # Only a synthetic transport fixture. There is no independent venue here.
                        return value["value"]
                    if kind == "frame":
                        return self.frame
                    data = getattr(self, "ready", None)
                    return data if data and data["body"]["parent"] == head else None

                def review():
                    peer = pruefung.Bridge(studien.Campaign(cfg, self.d.receiver))
                    while not stop.wait(0.005):
                        receipt = peer.review_once(self.sign("reviewer"))
                        peer.pulse("reviewer", self.sign("reviewer"))
                        if receipt == "WAIT_PHASE":
                            current = self.campaign.snapshot()
                            assert current["step"] == "REVIEW"
                            self.issue(
                                "phases",
                                current["head"],
                                dict(
                                    head=current["head"],
                                    study=self.key,
                                    reviewer=self.p["reviewer"],
                                    rule=self.p["rule"],
                                    regime="early",
                                    window=current["task"]["window"],
                                    at_ns=fixture.study.c.registration.time_ns(),
                                    phase=fixture.digest("market"),
                                    dependence_basis=fixture.digest("groups"),
                                    stationarity_basis=fixture.digest("test"),
                                    stationarity="PASS",
                                    independent="PASS",
                                    risk="PASS",
                                ),
                            )

                jobs.append(
                    pool.submit(
                        pruefung.serve_producer,
                        studien.Campaign(cfg, self.d.receiver),
                        delegate,
                        self.sign("producer"),
                        stop,
                        interval=0.005,
                    )
                )
                jobs.append(pool.submit(review))

        def market(self, ref):
            if automatic in ("archive", "clock"):
                (self.d.receiver / (ref["session"] + "-inputs")).mkdir(exist_ok=True)
            self.last_ref = ref
            return super().market(ref)

        def scheduled(self, session):
            from scripts.ops.scheduled_test_slots_v1 import host

            now = fixture.study.c.registration.time_ns()
            slot = int(session[-1])
            run = journal.Run(
                int(session.split("-")[1]), self.rule["revision"], int(now / 10**9), 1
            )
            item = dict(
                id=run.id,
                run_attempt=1,
                created_at=datetime.fromtimestamp(run.created, timezone.utc).strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                ),
                repository=dict(full_name=journal.PROJECT),
                head_repository=dict(full_name=journal.PROJECT),
                path=journal.WORKFLOW,
                workflow_id=journal.WORKFLOW_ID,
                event="schedule",
                head_branch="main",
                status="completed",
                conclusion="success",
                head_sha=run.sha,
                display_title=journal.FIVE_SLOT_TITLE,
            )
            with monkeypatch.context() as patch:
                patch.setattr(receiver, "github", lambda _: item)
                patch.setattr(journal.time, "time", lambda: now / 10**9)
                patch.setattr(journal.time, "time_ns", lambda: now)
                for state in ("ENQUEUED", "EXISTING"):
                    q = journal.Journal(self.d.receiver)
                    if automatic == "clock":
                        run = self.deliveries[slot]
                        assert run.session(slot) == session
                        assert self.clock_run(slot) == run
                        expected = [slot]
                    else:
                        response = receiver._apply_poll(
                            q, run.sha, None, None, dict(workflow_runs=[item])
                        )
                        assert response[run.id] == state
                        expected = [1, 2, slot]
                    plan = q.plan(run)
                    assert plan["requested"] == expected and plan["state"] == "NOT_REQUESTED"
                    host._recovery_guard(q, run, plan)
                cfg = dict(session_id=session, native_instrument_id=self.p["request"]["instrument"])

                def prepare():
                    return studien.prepared(q, run, slot, cfg, q.root / session)

                if automatic:
                    observer = prepare()
                    if slot == 5:
                        channel_for_child(
                            q.root / session, observer, monkeypatch, fixture, pool, stack, jobs
                        )
                    else:
                        assert observer is None
                    return
                with pytest.raises(ValueError, match="STUDY_WAIT_SELECTION"):
                    prepare()
                assert (
                    self.bridge.supply_once(lambda *a: self.ready, self.sign("producer"))
                    == "PUBLISHED"
                )
                with pytest.raises(ValueError, match="STUDY_WAIT_SELECTION"):
                    prepare()
                assert isinstance(self.bridge.review_once(self.sign("reviewer")), dict)

                def unavailable():
                    raise ValueError("PAUSED_DURING_PREPARATION")

                with pytest.raises(ValueError, match="PAUSED_DURING_PREPARATION"):
                    studien.prepared(q, run, slot, cfg, q.root / session, recheck=unavailable)
                # Resume the same bound session, without a premature shadow request.
                observer = prepare()
                if slot == 5:
                    assert observer[0].head == self.campaign.snapshot()["head"]
                else:
                    assert observer is None

        def notify(self, kind, head):
            if kind == "VERIFY" and self.campaign.snapshot()["step"] == "REVIEW":
                return super().notify(kind, head)
            self.bridge.notify(kind, head)
            for _ in range(2):
                result = self.bridge.review_once(self.sign("reviewer"))
                assert isinstance(result, dict), result

        def tick(self, data=None):
            if self.head is None:
                self.enroll()
            session = None
            if data is not None:
                session = data.get("selection", {}).get("body", {}).get("session")
                self.ready = fixture.sealed(
                    dict(
                        study=self.key,
                        parent=self.head,
                        producer=self.p["producer"],
                        rule=self.p["rule"],
                        known_ns=fixture.study.c.registration.time_ns(),
                        data=data,
                    )
                )
            if session:
                self.scheduled(session)
                self.ack = self.campaign.snapshot()
            elif automatic and data:
                end = time.monotonic() + 3
                while True:
                    self.ack = self.campaign.progress()
                    if self.ack["head"] != self.head:
                        break
                    assert time.monotonic() < end
                    time.sleep(0.01)
            else:
                if data:
                    assert self.campaign.progress()["head"] == self.head
                    assert (
                        self.bridge.supply_once(lambda *a: self.ready, self.sign("producer"))
                        == "PUBLISHED"
                    )
                    assert self.campaign.progress()["head"] == self.head
                    assert isinstance(self.bridge.review_once(self.sign("reviewer")), dict)
                self.ack = self.campaign.progress()
            self.head = self.ack["head"]
            if automatic and self.ack["witness_before_ns"]:
                # Do not jump the test clock over a still-open witness deadline.
                end = time.monotonic() + 3
                while self.d.get("witnesses", self.head, optional=True) is None:
                    assert time.monotonic() < end
                    time.sleep(0.005)
            if self.ack["witness_before_ns"] and not automatic:
                assert isinstance(self.bridge.review_once(self.sign("reviewer")), dict)
            self.steps.append(self.ack["step"])
            return self.ack

    # Series.sample rebuilds every earlier prefix. An independent reviewer can
    # reopen it at any time. Never truncate even an identical published GET.
    original_put = fixture.study.put
    reread = set()

    def publish_capture(path, value):
        if path.name != "paper-profile.json" and path.parent.parent.name != "public":
            return original_put(path, value)
        path.parent.mkdir(parents=True, exist_ok=True)
        data = json.dumps(value).encode()
        before = path.stat() if path.exists() else None
        fixture.peer.publish_bytes(path, data)
        if before is not None:
            after = path.stat()
            assert (after.st_ino, after.st_mtime_ns) == (before.st_ino, before.st_mtime_ns)
            reread.add(path.name)
        return fixture.study.sha256(path.read_bytes()).hexdigest()

    monkeypatch.setattr(fixture.study, "put", publish_capture)
    series = Sample(tmp_path, monkeypatch)
    tested_copy = []
    if automatic == "clock":
        # Interrupt the first receipt after the independent copy is durable.
        # Fail only the retrying reader's view of the supplier, leaving both
        # real workers and the producer's directory undisturbed.
        from copy import copy

        process = fixture.peer.process
        publish = fixture.peer.publish

        def interrupted(root, **options):
            if options["kind"] == "RECEIVE" and not tested_copy:
                d = options["directory"]
                key = options["expected"]
                target = d.owner / "events" / (key + ".json")

                def lost(folder, name, packet):
                    if folder == target.parent and name == key:
                        raise InterruptedError("lost delivery")
                    return publish(folder, name, packet)

                with monkeypatch.context() as transient:
                    transient.setattr(fixture.peer, "publish", lost)
                    with pytest.raises(InterruptedError, match="lost delivery"):
                        process(root, **options)
                missing = copy(d)

                def unavailable(group, *args, **kwargs):
                    if group == "originals":
                        raise FileNotFoundError("missing supplier")
                    return d.get(group, *args, **kwargs)

                missing.get = unavailable
                for delivered in (False, True):
                    if delivered:
                        # Simulate the already published target in the retrying reader only.
                        packet = next((d.owner / "reviewer-copies").glob("*.json"))
                        value = d.unwrap("events", key, json.loads(packet.read_bytes()))

                        def with_target(group, *args, **kwargs):
                            if group == "events":
                                return value
                            return unavailable(group, *args, **kwargs)

                        missing.get = with_target
                    with pytest.raises(FileNotFoundError, match="missing supplier"):
                        process(root, **dict(options, directory=missing))
                    assert not target.exists()
                    tested_copy.append(delivered)
            return process(root, **options)

        monkeypatch.setattr(fixture.peer, "process", interrupted)
    with ThreadPoolExecutor(max_workers=3) as pool:
        try:
            with ExitStack() as stack:
                fixture.complete(series, monkeypatch, proof)
                assert {"paper-profile.json", "receipts.json", "mark.json"} <= reread
        finally:
            stop.set()
            for job in jobs:
                job.result(timeout=30)
    if automatic:
        (done,) = list((tmp_path / "mail" / "completion").glob("*.json"))
        assert json.loads(done.read_bytes())["value"]["completed"]
        latest = max(
            json.loads(p.read_bytes())["body"]["value"]["at_ns"]
            for p in (tmp_path / "mail").glob("*_health.json")
        )
        assert not series.bridge.alerts(latest)
        assert len(series.bridge.alerts(latest + 181 * 10**9)) == 2
        producer = tmp_path / "mail" / "producer_health.json"
        producer.write_bytes((tmp_path / "mail" / "reviewer_health.json").read_bytes())
        assert series.bridge.alerts(latest) == {"STUDY_PRODUCER_UNVERIFIED"}
    if automatic == "clock":
        assert tested_copy == [False, True]
        assert series.deliveries[4].id != series.deliveries[5].id
        assert series.deliveries[4].created < series.deliveries[5].created
    assert series.steps[:6] == [
        "REGISTER",
        "SHADOW_BIND",
        "SHADOW_COMMIT",
        "SHADOW_OUTCOME",
        "PAPER_BIND",
        "PAPER_EVENT",
    ]
    assert series.adapter.done and series.campaign.snapshot()["head"] == series.adapter.head
    if automatic in ("archive", "clock"):
        # A cold reader must verify every supplier original, even after delivery.
        packets = list((series.d.owner / "originals").glob("*.json"))
        assert len(packets) == 8
        for path in packets:
            saved = path.read_bytes()
            path.unlink()
            with pytest.raises((ValueError, FileNotFoundError)):
                series.campaign.snapshot()
            path.write_bytes(saved)
        assert series.campaign.snapshot()["head"] == series.adapter.head
        if automatic == "clock":
            _cold_archive_check(series, packets[0], n1_path_reservation)
        rows = {path: path.read_bytes() for path in packets}
        for path in packets:
            path.unlink()
        with pytest.raises(FileNotFoundError):
            series.campaign.snapshot()
        for path, data in rows.items():
            path.write_bytes(data)
        (plan,) = series.d.receiver.glob("*/opening-plan.json")
        original = plan.read_bytes()
        altered = json.loads(original)
        altered["source_hashes"].pop("mark")
        plan.write_text(json.dumps(altered))
        with pytest.raises(ValueError, match="ORIGINAL"):
            series.campaign.snapshot()
        plan.write_bytes(b'{"source_hashes":{},' + original.lstrip()[1:])
        with pytest.raises(ValueError, match="DUPLICATE"):
            series.campaign.snapshot()
        plan.write_bytes(original)
        token = next((series.d.owner / "witnesses").glob("*.json"))
        saved = token.read_bytes()
        token.unlink()
        with pytest.raises(FileNotFoundError):
            series.campaign.snapshot()
        token.write_bytes(saved)
        assert series.campaign.snapshot()["head"] == series.adapter.head
    ctl.dump(tmp_path / "checkpoint" / (series.key + ".json"), dict(digest="0" * 64))
    if automatic in ("archive", "clock"):
        with pytest.raises(ValueError, match="SIGNATURE_UNPROVEN"):
            fixture.study.c.review.rule(series.p, series.d, fixture.study.c.registration.time_ns())
        ctl.dump(
            tmp_path / "checkpoint" / (series.key + ".json"),
            series.d.wrap(
                "checkpoints",
                series.key,
                dict(study=series.key, digest="0" * 64, at_ns=480 * 10**9, expires_ns=500 * 10**9),
                series.sign("assessor"),
            ),
        )
    with pytest.raises(ValueError, match="REVOCATION"):
        fixture.study.c.review.rule(series.p, series.d, fixture.study.c.registration.time_ns())


def _cold_archive_check(series, packet, reservation):
    """Cold process, no inherited Python objects, only public fixture keys and paths."""
    from pathlib import Path
    import subprocess

    repo = Path(__file__).resolve().parents[2]
    script = """
import sys,json,time
from pathlib import Path
from src.experiments import double_play_study_originals_v2 as originals
from src.experiments import double_play_study_control_v1 as study
from src.experiments.double_play_study_trust_v1 import VerifiedDirectory
from src.experiments.double_play_comparison_lock_v1 import digest
# Only the synthetic TEST selection has no native N5 equivalent.
originals.assignment=lambda cfg,s,*a:digest([cfg,s])
from src.ops import nonlive_write_paths_v1 as boundary
root,owner,receiver,inbox,keys,key,head,reservation,missing=sys.argv[1:]
live = Path(reservation)
boundary._account_home = lambda: live.parent
try:
    boundary.require_nonlive_write_paths_v1(live / "host")
except ValueError as exc:
    assert str(exc).startswith("N1_LIVE_WRITE_PATH_OVERLAP:"), exc
else:
    raise AssertionError("offline reservation missing in cold reader")
directory=VerifiedDirectory(Path(owner),Path(receiver),Path(inbox),keys=json.loads(keys),checkpoint=lambda k:None)
start=time.monotonic()
try:
    state=study.current(Path(root),program=directory.get("programs",key),trusted=key,directory=directory)
except FileNotFoundError as e:
    assert missing and e.filename==missing
else:
    assert not missing and state["head"]==head
print("cold seconds",time.monotonic()-start)
"""
    d = series.d
    args = [
        str(repo / "scripts/pt"),
        "-B",
        "-c",
        script,
        str(series.campaign.root),
        str(d.owner),
        str(d.receiver),
        str(d.inbox),
        json.dumps(d.keys),
        series.key,
        series.adapter.head,
        str(reservation.resolve()),
    ]
    saved = packet.read_bytes()
    for missing in ("", str(packet), ""):
        if missing:
            packet.unlink()
        try:
            subprocess.run([*args, missing], check=True, cwd=repo, timeout=45)
        finally:
            if missing:
                packet.write_bytes(saved)


def test_feedback_distribution_consumption_and_no_validation_fit(
    tmp_path, monkeypatch, n1_path_reservation
):
    from tests.ops import test_scheduled_shadow_original_v1 as local

    fw = local.future

    def step(day, slot):
        args = local._case(tmp_path.resolve(), monkeypatch, day, slot)
        got = fw._settle(*args)
        assert fw._settle(*args) == got
        return got

    first = step(1, 1)["online"]
    assert first["distribution"]["models"]["original"]["status"] == "NO_VALID_SCALE"
    result = step(2, 1)
    second = result["online"]
    proof = second["distribution"]["consumption"]
    assert proof["current"] == first["after"] == second["before"]
    assert proof["prior"] == first["before"] and proof["prediction_change"]
    row = dict(status="RESEARCH_VERIFIED", prospective=result)
    slots = {
        "1": [row],
        "5": [
            dict(status="NO_FILL"),
            dict(status="RESEARCH_VERIFIED", double_play_study=dict(status="NO_MATCH")),
        ],
    }
    counts = ctl.evidence_levels(slots)
    assert counts["1"]["forecast_changed"] == counts["1"]["learned"] == 1
    assert not any(v for k, v in counts["5"].items() if k != "processed")
    check = step(3, 4)["online"]
    assert check["after"] is None and not check["training"]
    models = check["distribution"]["models"]
    assert any("rolling" in m["estimates"] for m in models.values())
    assert step(4, 1)["online"]["before"] == second["after"]


def test_standardized_t_and_gaussian_thresholds():
    from src.experiments.double_play_uncertainty_v1 import score

    assert 2 * score(-3, 1, True)["pit"] == pytest.approx(0.01172481100395)
    assert 2 * score(-3, 1, False)["pit"] == pytest.approx(0.00269979606326)
    for student in (False, True):
        for level, band in score(0, 1, student)["bands"].items():
            assert 2 * score(band["width"] / 2, 1, student)["pit"] - 1 == pytest.approx(
                int(level) / 100
            )


@pytest.mark.parametrize(
    "offers",
    [
        False,
        True,
        "spare",
        "late",
        "restart",
        "boundary",
        "fixed",
        "wrong",
        "premature",
        "lost",
        "lost_sql",
        "ambiguous",
        "after_prepare",
        "after_approval",
        "after_append",
        "lost_history",
        "spent",
    ],
)
def test_followup_from_closed_research_to_second_decision(tmp_path, monkeypatch, offers):
    from tests.ops import test_double_play_research_v1 as fixture
    from scripts.ops.autonomy_control_v1 import studien, folge
    from src.experiments.double_play_comparison_lock_v1 import digest, sealed

    # Short synthetic slots only. Production scheduling keeps its native 7200 seconds.
    monkeypatch.setattr(folge, "DURATION", 69)

    class Plain(fixture.Prevent):
        def start(self, run):
            self.scenario = run
            super().start(run)

        def enroll(self):
            self.p.pop("purpose")
            fixture.at.signed.SignedSeries.enroll(self)

    s = Plain(tmp_path, monkeypatch)
    with pytest.raises(fixture.Halt):
        s.sample(monkeypatch, fixture.at.prior.proof.__wrapped__())
    req = tmp_path / "requests"
    req.mkdir()
    for name in ("capacity", "next", "followup", "approval"):
        (req / name).mkdir()
    cp = tmp_path / "anchor"
    cp.mkdir()
    ctl.dump(cp / (s.key + ".json"), dict(digest=s.latest))
    cfg = dict(
        root=str(s.root),
        program=s.key,
        owner=str(s.d.owner),
        inbox=str(s.d.inbox),
        keys=s.d.keys,
        checkpoints=str(cp),
        revision=s.rule["revision"],
        timeout=3,
        requests=str(req),
        followups=True,
        max_blocks=512,
        scope=None,
        learning_store=str(tmp_path),
    )

    def reopen():
        return studien.Campaign(cfg, s.d.receiver)

    assert reopen().progress()["followup"] == "CAPACITY_HOLD"
    assert aufsicht.study_state(reopen(), 0) == {"STUDY_CAPACITY_HOLD"}
    report = fixture.loop.study_research(**fixture.address(s))
    n = report["body"]["agenda"]["body"]["allocation"]["total"]
    cfg["max_blocks"] = n + int(offers in ("spare", "restart"))
    assert aufsicht.study_state(reopen(), 0) == {"STUDY_AWAITING_SUCCESSOR"}
    for _ in range(2):
        assert reopen().progress()["followup"] == "WAIT_ORIGINAL_WINDOWS"
    assert aufsicht.study_state(reopen(), 0) == {"STUDY_WAIT_ORIGINAL_WINDOWS"}
    (path,) = list((req / "followup").iterdir())
    demand = json.loads(path.read_bytes())["value"]
    assert demand["requirements"]["total"] == n
    draft = fixture.future(s.p, cfg["max_blocks"])
    if offers is True:
        draft["calendar"][0]["shadow"] = fixture.at.signed.study.prior.window(72, 7100)
    end = draft["request"]["expiry_ns"]
    terms = s.d.get("guarantees", s.rule["guarantee"])["terms"]["body"]
    replacement = sealed(dict(terms, coverage=dict(terms["coverage"], through_ns=end)))
    ref = replacement["sha256"]
    rule = sealed(dict(s.rule, through_ns=end, guarantee=ref))
    draft["rule"] = rule["sha256"]
    s.issue("rules", draft["rule"], rule)
    s.issue("guarantees", ref, dict(status="VALID", terms=replacement))
    s.issue(
        "coverage",
        ref,
        dict(s.coverage, terms=ref, limits=replacement["body"]["coverage"], through_ns=end),
    )
    s.clock[0] = 7000  # The signed proposal is now issued.
    if offers in ("spare", "fixed"):
        s.clock[0] = 7300
    if offers == "premature":
        s.clock[0] = 6999
    if offers and offers != "fixed":
        pairs = [
            dict(block=b, window=w)
            for b, w in zip(draft["calendar"], draft["request"]["windows"], strict=True)
        ]
        template = dict(draft, calendar=[], request=dict(draft["request"], windows=[]))
        s.issue(
            "offers",
            path.stem,
            dict(
                demand=digest("wrong table" if offers == "wrong" else demand),
                template=template,
                pairs=list(reversed(pairs)),
            ),
        )
    else:
        s.issue("drafts", path.stem, dict(demand=digest(demand), draft=draft))
    if offers == "ambiguous":
        s.issue("drafts", path.stem, dict(demand=digest(demand), draft=draft))
        with pytest.raises(ValueError, match="STUDY_AMBIGUOUS_DRAFT"):
            reopen().progress()
        assert not list((req / "approval").iterdir()) and not list((req / "next").iterdir())
        return
    if offers == "after_prepare":
        prepare = folge.loop.study_prepare_followup

        def delayed(*args, **kwargs):
            result = prepare(*args, **kwargs)
            s.clock[0] = 7300
            return result

        monkeypatch.setattr(folge.loop, "study_prepare_followup", delayed)
        assert reopen().progress()["followup"] == "WAIT_ORIGINAL_WINDOWS"
        assert not list((req / "approval").iterdir()) and not list((req / "next").iterdir())
        return
    if offers == "wrong":
        with pytest.raises(ValueError, match="STUDY_DEMAND"):
            reopen().progress()
        return
    if offers in ("premature", "fixed"):
        assert reopen().progress()["followup"] == (
            "WAIT_ISSUANCE" if offers == "premature" else "WAIT_ORIGINAL_WINDOWS"
        )
        assert not list((req / "approval").iterdir()) and not list((req / "next").iterdir())
        return
    assert reopen().progress()["followup"] == "WAIT_MANDATE"
    assert aufsicht.study_state(reopen(), 0) == {"STUDY_WAIT_MANDATE"}
    (packet,) = list((req / "approval").iterdir())
    child = json.loads(packet.read_bytes())["value"]
    key = digest(child)
    if offers == "spare":
        assert child["calendar"] == draft["calendar"][1:] and len(child["calendar"]) == n
        assert reopen().progress()["followup"] == "WAIT_MANDATE"
        return
    s.issue("programs", key, sealed(child))
    s.issue("orders", key, dict(s.order, study=key, reviewer=child["reviewer"], through_ns=end))
    status = dict(s.status, terms=ref, study=key, expires_ns=end)
    s.issue("status", key, status)
    ctl.dump(cp / (key + ".json"), dict(digest=digest(status)))
    limit = child["calendar"][0]["shadow"]["start_ns"] - child["request"]["embargo_ns"]
    if offers == "after_approval":
        send = folge.Bridge.request

        def slow(self, kind, key, value):
            result = send(self, kind, key, value)
            if kind == "approval":
                s.clock[0] = 7300
            return result

        monkeypatch.setattr(folge.Bridge, "request", slow)
        assert reopen().progress()["followup"] == "WAIT_WITHDRAWAL"
        assert not list((req / "next").iterdir())
        return
    if offers in ("late", "boundary"):
        monkeypatch.setattr(
            fixture.control.registration, "time_ns", lambda: limit - int(offers == "boundary")
        )
    if offers == "late":
        assert reopen().progress()["followup"] == "WAIT_WITHDRAWAL"
        assert not list((req / "next").iterdir())
        assert aufsicht.study_state(reopen(), limit) == {"STUDY_WAIT_WITHDRAWAL"}
        return
    # Lose the process immediately after publishing the successor link.
    prior_campaign = reopen()
    if offers == "lost_sql":
        original = folge.Bridge.request

        def interrupted(self, kind, key, value):
            address = original(self, kind, key, value)
            if kind == "next":
                raise OSError("after publication")
            return address

        with monkeypatch.context() as cut:
            cut.setattr(folge.Bridge, "request", interrupted)
            with pytest.raises(OSError, match="after publication"):
                prior_campaign.progress()
        (link,) = list((req / "next").iterdir())
        saved = link.read_bytes()
        assert reopen().key == s.key
        assert reopen().progress()["step"] == "REGISTER"
        assert reopen().key == key and link.read_bytes() == saved
        return
    assert folge.follow(prior_campaign, prior_campaign.snapshot()) == ("AUTHORIZED_CHILD", key)
    (link,) = list((req / "next").iterdir())
    saved = link.read_bytes()
    if offers == "after_append":
        store = fixture.control.store
        append = store.append

        def delayed_append(db, who, *args, **kwargs):
            result = append(db, who, *args, **kwargs)
            if who == key:
                s.clock[0] = 7300
            return result

        monkeypatch.setattr(store, "append", delayed_append)
        with pytest.raises(ValueError, match="STUDY_LATE"):
            reopen().progress()
        with store.reader(s.root) as db:
            assert not db.execute("SELECT 1 FROM study_v1 WHERE study=?", (key,)).fetchall()
            assert not db.execute("SELECT 1 FROM used_v1 WHERE kind='followup'").fetchall()
            assert folge.succession.pending(db, s.key)[1]["event"] == "LINKED"
        assert reopen().progress()["followup"] == "WAIT_WITHDRAWAL"
        return
    if offers == "lost_history":
        with fixture.control.store.locked(s.root) as db:
            db.execute("DELETE FROM study_successions_v1 WHERE study=?", (s.key,))
        with pytest.raises(ValueError, match="STUDY_SUCCESSION"):
            reopen()
        return
    if offers == "boundary":
        assert reopen().progress()["step"] == "REGISTER"
        return
    if offers == "lost":
        link.unlink()
        with pytest.raises(ValueError, match="STUDY_LINK_MISSING"):
            reopen()
        return
    if offers in ("restart", "spent"):
        s.clock[0] = 7300
        assert reopen().progress()["followup"] == "WAIT_WITHDRAWAL"
        revocation = dict(
            study=s.key,
            head=s.head,
            report=report["sha256"],
            child=key,
            order=digest(s.d.get("orders", key)),
            round=None,
            decision="REVOKE_UNREGISTERED",
            authority="NONE",
        )
        s.issue("withdrawals", key, dict(revocation, child=digest("other")))
        with pytest.raises(ValueError, match="STUDY_WITHDRAWAL"):
            reopen().progress()
        s.issue("withdrawals", key, revocation)
        if offers == "spent":
            with fixture.control.store.locked(s.root) as db:
                db.execute(
                    "INSERT INTO used_v1(kind,value,study) VALUES('followup',?,?)",
                    (report["sha256"], key),
                )
            with pytest.raises(ValueError, match="STUDY_SUCCESSION"):
                reopen().progress()
            assert link.read_bytes() == saved and len(list((req / "followup").iterdir())) == 1
            return
        assert reopen().progress()["followup"] == "WAIT_ORIGINAL_WINDOWS"
        assert reopen().progress()["followup"] == "WAIT_ORIGINAL_WINDOWS"
        (new,) = [f for f in (req / "followup").iterdir() if f != path]
        renewed = json.loads(new.read_bytes())["value"]
        assert renewed["round"] and link.read_bytes() == saved
        s.issue("offers", new.stem, dict(demand=digest(renewed), template=template, pairs=pairs))
        assert reopen().progress()["followup"] == "WAIT_MANDATE"
        (proposal,) = [f for f in (req / "approval").iterdir() if f != packet]
        fresh = json.loads(proposal.read_bytes())["value"]
        assert fresh["calendar"] == draft["calendar"][1:]
        alternate = digest(fresh)
        s.issue("programs", alternate, sealed(fresh))
        s.issue(
            "orders",
            alternate,
            dict(s.order, study=alternate, reviewer=fresh["reviewer"], through_ns=end),
        )
        updated = dict(status, study=alternate)
        s.issue("status", alternate, updated)
        ctl.dump(cp / (alternate + ".json"), dict(digest=digest(updated)))
        assert reopen().progress()["step"] == "REGISTER"
        assert reopen().key == alternate and link.read_bytes() == saved
        with fixture.control.store.reader(s.root) as db:
            assert db.execute("SELECT study FROM used_v1 WHERE kind='followup'").fetchall() == [
                (alternate,)
            ]
        return
    bad = json.loads(saved)
    bad["value"]["head"] = digest("different predecessor")
    ctl.dump(link, bad)
    with pytest.raises(ValueError, match="STUDY_PARENT"):
        reopen()
    ctl.save(link, saved)
    approval = packet.read_bytes()
    ctl.dump(packet, dict(json.loads(approval), study=digest("wrong")))
    with pytest.raises(ValueError, match="STUDY_APPROVAL"):
        reopen()
    ctl.save(packet, approval)
    assert reopen().progress()["step"] == "REGISTER"
    s.clock[0] = 7001
    assert reopen().progress()["step"] == "SHADOW_BIND"
    assert reopen().key == key
    with fixture.control.store.reader(s.root) as db:
        assert db.execute(
            "SELECT study FROM used_v1 WHERE kind='followup' AND value=?", (report["sha256"],)
        ).fetchall() == [(key,)]
    if offers is True:
        # Keep the actual successor journal, its new mandate, reviewer and status.
        bound = reopen().snapshot()
        assert key != s.key and child["research_parent"] == fixture.research.parent(
            s.p, s.head, report
        )
        s.p, s.key, s.latest, s.head = child, key, digest(status), bound["head"]
        s.tick = fixture.at.signed.SignedSeries.tick.__get__(s)
        run = s.scenario
        run.block = 34
        run.series[4] = "172"
        run.state = bound["context"]["native"]
        run.orders = bound["context"]["orders"]
        run.source = s.source
        send = s.send

        def observe(data, step):
            result = send(data, step)
            if step == "SHADOW_OUTCOME":
                raise fixture.Halt()
            return result

        s.send = observe
        with pytest.raises(fixture.Halt):
            run.shadow(4)
        later = reopen().snapshot()
        assert later["head"] == s.head and later["step"] == "SHADOW_OUTCOME"
        decision = later["context"]["commit"]["body"]["record"]["body"]
        assert decision["decision"] == "exit-4" and decision["target_ns"] == 7182 * 10**9
        assert later["context"]["selection"]["body"]["session"] == "scheduled-172-s4"
        assert s.d.get("witnesses", s.head)["study"] == key


@pytest.mark.parametrize("shape", ["complete", "partial", "short"])
def test_replicated_paper_reader_withdrawal_and_paired_path(tmp_path, monkeypatch, shape):
    from tests.ops import test_double_play_research_v1 as fixture
    from tests.ops.test_double_play_study_paper_v1 import SignedSeries
    from scripts.ops.autonomy_control_v1 import papiermodell, pruefung
    from src.experiments.double_play_comparison_lock_v1 import digest
    from src.experiments import double_play_research_v1 as research

    signed = SignedSeries(tmp_path, monkeypatch)
    old, plan, panel, rows, models = fixture.selection_fixture()
    window = fixture.at.signed.study.prior.window
    old.update(
        family=digest("original"), source=digest("source"), calendar=[dict(shadow=window(4, 300))]
    )
    old["request"] = dict(old["request"], windows=[window(5, 400)])
    if shape == "partial":
        for row in rows:
            if row["regime"] == "late":
                for method in row["observations"].values():
                    method.update(choice="TURN", terminal_net=row["accounts"]["TURN"])
    result = research.selection.select(plan, panel, rows, models, True)
    prior = research.selection.proposal(digest(old), digest("head"), 1, result)
    old["learning"]["predecessor"] = prior

    def conclude():
        return research.conclude(old, plan, panel, rows, panel["body"]["next_step"], result, True)

    report = conclude()
    active = fixture.future(old, 2)
    active["learning"] = dict(models=models)
    target = digest(active)
    cfg = dict(revision="d" * 40, timeout=2, requests=str(tmp_path), program=target)
    c = SimpleNamespace(directory=signed.d, key=target, root=tmp_path, cfg=cfg, p=active)
    for name in ("consumption", "comparison"):
        (tmp_path / name).mkdir()
    trial = dict(
        scope="PAPER_COUNTERFACTUAL",
        study=digest(old),
        head=digest("done"),
        target=target,
        revision=cfg["revision"],
        models=models["sha256"],
        methods=prior["by_regime"],
        control="TURN",
        issued_ns=7000 * 10**9,
        expires_ns=7400 * 10**9,
    )

    def grant():
        trial.update(report=report["sha256"])
        signed.latest = cfg["paper_trial"] = digest(trial)
        signed.issue("paper_trials", signed.latest, trial)

    # Exercise the one-sided refusal in isolation, then read the positive case from disk.
    monkeypatch.setattr(papiermodell.study.registration, "time_ns", lambda: 7200 * 10**9)
    bridge = pruefung.Bridge(c)
    grant()
    with monkeypatch.context() as refusal:
        refusal.setattr(papiermodell.loop, "_study_report", lambda *a, **kw: (old, report, 1))
        with pytest.raises(
            ValueError, match="TRIAL_NO_MODEL_WINNER" if shape == "partial" else "TRIAL_EXPOSURE"
        ):
            bridge.exchange()
    assert report["body"]["outcomes"]["missing_exposures"] == [
        dict(regime=r, side="SHORT") for r in ("early", "late")
    ]
    seen = set()
    for row in rows:
        if shape == "short" or row["regime"] in seen:
            row["sides"] = ["SHORT"]
        seen.add(row["regime"])
    result = research.selection.select(plan, panel, rows, models, True)
    report = conclude()
    # Synthetic numerical history. Real delta writes, chain, signed program and
    # cold result reconstruction. This does not claim independent market inputs.
    from src.experiments.double_play_comparison_lock_v1 import sealed

    store = papiermodell.study.store
    c.root = tmp_path / "numeric"
    c.root.mkdir(mode=0o700)
    key = digest(old)
    signed.issue("programs", key, sealed(old))
    state = dict(build=papiermodell.study._build(), trust=signed.d.identity, step="REGISTER")
    previous = None
    observations = panel["body"]["observations"]
    with store.locked(c.root) as db:
        for i, score in enumerate(rows, 1):
            partial = sealed(dict(panel["body"], observations=observations[:i]))
            previous = papiermodell.loop._panel_append(db, key, plan, 1, previous, partial)
            state.update(panel=previous["sha256"])
            if i == len(rows):
                state.update(
                    step="DONE",
                    comparison=result,
                    action=panel["body"]["next_step"],
                    research=report,
                )
            state = store.append(
                db, key, state, dict(peer={"fixture": True}, record=dict(comparison=score)), i
            )
    trial["head"] = state["head"]
    grant()
    if shape != "complete":
        from scripts.ops.autonomy_control_v1 import folge

        (tmp_path / "followup").mkdir()
        ack = dict(head=state["head"], task=None, research=report)
        closed = SimpleNamespace(
            directory=c.directory,
            key=key,
            root=c.root,
            cfg=dict(cfg, followups=True, max_blocks=10000),
            p=old,
            snapshot=lambda: ack,
        )
        hold = "NO_MODEL_WINNER" if shape == "partial" else "UNPAIRED_DIRECTIONS"
        for _ in range(2):
            assert folge.follow(closed, ack) == (hold, None)
        assert aufsicht.study_state(closed, 0) == {"STUDY_" + hold}
        (packet,) = list((tmp_path / "followup").iterdir())
        demand = json.loads(packet.read_bytes())["value"]
        assert demand["holds"] == [hold] and demand["authority"] == "NONE"
        with pytest.raises(
            ValueError, match="TRIAL_NO_MODEL_WINNER" if shape == "partial" else "TRIAL_EXPOSURE"
        ):
            bridge.exchange()
        return
    exchange = bridge.exchange()
    assert report["body"]["outcomes"]["adverse"]["below_control"] == 120

    forecast = dict(status="FROZEN", models=models["sha256"], choices=dict(sgd="CLOSE"))

    def observe(session, decision):
        return exchange.observe(
            dict(
                head=digest("s"),
                context=dict(
                    regime="early",
                    selection=dict(body=dict(session=session)),
                    predictions={decision: forecast},
                ),
            ),
            decision,
        )

    assert observe("a", "first")["choice"] == "CLOSE"
    row = dict(
        session="a",
        decisions=["first"],
        report=digest("result"),
        regime="early",
        models=models["sha256"],
        status="PAIRED",
        forecast=digest(forecast),
        observations=dict(sgd=dict(path=["CLOSE"], choice="CLOSE", terminal_net="1/2")),
        accounts=dict(TURN="1/4", CLOSE="1/2"),
    )
    with pytest.raises(ValueError, match="TRIAL_FORECAST"):
        bridge.comparison.compare(dict(row, forecast=digest("other")))
    (file,) = list((tmp_path / "consumption").iterdir())
    saved = file.read_bytes()
    altered = json.loads(saved)
    altered["value"]["head"] = digest("different witness")
    ctl.dump(file, altered)
    with pytest.raises(ValueError, match="TRIAL_CONSUMPTION"):
        bridge.comparison.compare(row)
    ctl.save(file, saved)
    assert bridge.comparison.compare(row)["delta"] == "1/4"
    signed.issue("reviews", row["report"], dict(study=c.key, report=row["report"], comparison=row))
    with store.locked(c.root) as db:
        store.append(
            db,
            c.key,
            dict(step="DONE"),
            dict(peer={"fixture": True}, record=dict(comparison=row)),
            7200 * 10**9,
        )
    assert bridge.comparison.settle("a")["delta"] == "1/4"
    signed.issue(
        "reviews",
        row["report"],
        dict(study=c.key, report=row["report"], comparison=dict(row, session="other")),
    )
    with pytest.raises(ValueError, match="TRIAL_REVIEW"):
        bridge.comparison.settle("a")
    assert observe("b", "next")["method"] == "sgd"
    signed.latest = digest("withdrawn")
    assert observe("b", "last")["choice"] == "TURN"
    signed.latest = cfg["paper_trial"]
    assert observe("b", "restored")["status"] == "FALLBACK"
    assert (
        bridge.comparison.compare(
            dict(
                row,
                session="b",
                decisions=["next", "last", "restored"],
                forecast=digest([forecast] * 3),
            )
        )["status"]
        == "NO_COMPARISON"
    )
    signed.latest = cfg["paper_trial"]
    monkeypatch.setattr(papiermodell.study.registration, "time_ns", lambda: trial["expires_ns"])
    assert observe("c", "next")["status"] == "FALLBACK"


def test_two_authorized_transitions(tmp_path, monkeypatch):
    from tests.ops import test_autonomy_control_v1 as fixture

    mgr = fixture.rig.__wrapped__(tmp_path, monkeypatch)
    assert [ctl.cycle(mgr), ctl.cycle(mgr)] == ["WAIT_HEALTH", "ACCEPTED"]
    first = ctl.deployed()
    gate = ctl.directory / "enabled.json"
    plan = json.loads(ctl.private(gate))
    revision = "a" * 40
    second = tmp_path / "second"
    second.mkdir()
    for name in ctl.names:
        ctl.save(second / name, b"next")
    plan["releases"][revision] = {
        "path": str(second),
        "digest": ctl.fingerprint(ctl.payload(second)),
        "from": ctl.fingerprint(first),
    }
    for rev, target in [(revision, b"next"), (fixture.rev, b"new")]:
        plan["releases"][rev]["from"] = ctl.fingerprint(ctl.deployed())
        ctl.dump(gate, plan)
        monkeypatch.setattr(ctl, "head", lambda: rev)
        assert [ctl.cycle(mgr), ctl.cycle(mgr), ctl.cycle(mgr)] == [
            "WAIT_HEALTH",
            "ACCEPTED",
            "RECEIVER_OK",
        ]
        assert set(ctl.deployed().values()) == {target}
    assert mgr.events == ["drain", "stop", "start"] * 3


def test_real_mailbox_rejects_mismatch_and_reads_original(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from tests.ops import test_double_play_study_paper_v1 as fixture
    from scripts.ops.autonomy_control_v1 import pruefung

    signed = fixture.SignedSeries(tmp_path, monkeypatch)
    run = fixture.study.prior.Run(monkeypatch, fixture.study.native.proof.__wrapped__())
    run.shadow()
    run.account()
    signed.start(run)
    run.clock[0] = 301
    head = signed.head
    public = dict(rule=signed.p["rule"], producer=signed.p["producer"])
    cfg = dict(requests=str(tmp_path), timeout=4)
    for name in ("producer", "signatures", "frame"):
        (tmp_path / name).mkdir()
    campaign = SimpleNamespace(directory=signed.d, key=signed.key, cfg=cfg, p=signed.p)
    b = pruefung.Bridge(campaign)
    monkeypatch.setattr(b, "head", lambda: head)
    original = fixture.sealed(
        dict(study=campaign.key, parent=head, known_ns=1, data={"synthetic": True}, **public)
    )
    wrong = fixture.sealed(dict(original["body"], data={"synthetic": False}))
    request = Event()
    send = b.request

    def notify(*args):
        key = send(*args)
        request.set()
        return key

    monkeypatch.setattr(b, "request", notify)
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(signed.d.wrap, "inbox", head, original, b.sign)
        assert request.wait(2)
        assert b.supply_once(lambda *a: None, signed.sign("producer")) == "WAIT_ORIGINAL"
        with pytest.raises(ValueError, match="ORIGINAL"):
            b.supply_once(lambda *a: wrong, signed.sign("producer"))
        assert not list((tmp_path / "signatures").iterdir())
        assert b.supply_once(lambda *a: original, signed.sign("producer")) == "PUBLISHED"
        assert signed.d.unwrap("inbox", head, future.result()) == original
        request.clear()
        ctx = dict(selection=fixture.sealed(dict(session="scheduled-123-s5")))
        future = pool.submit(b.frame, "EXIT", "id", "-1", dict(capture="01"), ctx)
        assert request.wait(2)
        assert b.supply_once(lambda *a: {"model": "frozen"}, signed.sign("producer")) == "PUBLISHED"
        assert future.result() == {"model": "frozen"}


def test_storage_pressure_and_release_withdrawal(tmp_path, monkeypatch):
    from scripts.ops.autonomy_control_v1 import studien
    from src.experiments import double_play_study_store_v1 as store

    dirs = ("root", "requests", "owner", "inbox", "checkpoints")
    cfg = {name: str(tmp_path / name) for name in dirs}
    for name in dirs:
        (tmp_path / name).mkdir()
    manifest = tmp_path / "manifest"
    ctl.dump(manifest, cfg)
    release = dict(study=dict(path=str(manifest), digest=ctl.sha(manifest.read_bytes())))
    monkeypatch.setattr(
        store, "capacity", lambda p, **kw: dict(status="STOP" if p.name == "requests" else "OK")
    )
    assert aufsicht.study_alerts(release) == {"STORAGE_requests_STOP"}
    with pytest.raises(ValueError, match="CAPACITY_STOP"):
        store.require_capacity(tmp_path / "requests", planned=999999)
    monkeypatch.setattr(ctl, "receiver", tmp_path)
    monkeypatch.setattr(ctl, "directory", tmp_path / "autonomy-v1")
    monkeypatch.setenv("PEAK_TRADE_PAPER_ONLY", "1")
    with pytest.raises(ValueError, match="APPROVAL_WITHDRAWN"):
        studien.enrollment(SimpleNamespace(root=tmp_path / "receiver"), "a" * 40)


def channel_for_child(root, observer, patch, fixture, pool, stack, jobs):
    """The test replaces the market driver. A real child receives the scheduled channel."""
    import fcntl
    import subprocess
    from queue import Queue
    from scripts.ops.scheduled_test_slots_v1 import host
    from scripts.ops.autonomy_control_v1 import studien

    child = Queue()
    script = """
from contextlib import ExitStack
from types import SimpleNamespace
import json,sys
from scripts.ops import run_zkp_lane1_paper_v1 as driver
from src.experiments.double_play_study_sources_v1 import metadata
with ExitStack() as stack:
    remote=driver._paper_receiver(stack)
    assert remote
    print("ready",flush=True)
    for line in sys.stdin:
        method,*args=json.loads(line)
        if method=="market":
            capture,spec,hashes,mark=args
            args=[capture, SimpleNamespace(native_contract=metadata(spec),source_hashes=hashes,mark=mark)]
        getattr(remote,method)(*args)
        print("ok",flush=True)
"""

    def probe(command, **kwargs):
        assert len(kwargs["pass_fds"]) == 2 and command[2] == "scripts.ops.slot5_paper_v1"
        kwargs.update(stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=None, text=True)
        kwargs.pop("check")
        with subprocess.Popen([command[0], "-B", "-c", script], **kwargs) as p:
            child.put(p)
            try:
                p.wait(timeout=45)
            finally:
                if p.poll() is None:
                    p.kill()
            return p

    patch.setattr(host, "subprocess", SimpleNamespace(run=probe, DEVNULL=subprocess.DEVNULL))
    patch.setattr(host, "preflight", lambda: None)

    def dispatch():
        with (root.parent / "slot-5.lock").open("ab") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            studien.dispatch(
                observer, root, lambda: host.call_starter(5, ["start", "--run-root", root], lock)
            )

    jobs.append(pool.submit(dispatch))
    proc = child.get(timeout=10)
    stack.callback(proc.stdin.close)
    assert proc.stdout.readline().strip() == "ready"

    class Driver:
        def __init__(self, *args):
            assert observer[0].head == args[1]

        def __getattr__(self, key):
            if key not in ("begin", "before", "after", "finish", "market"):
                return getattr(observer[0], key)

            def send(*args):
                if key == "market":
                    capture, value = args
                    args = [
                        capture,
                        value.native_contract.to_dict(),
                        value.source_hashes,
                        str(value.mark),
                    ]
                print(json.dumps([key, *args], default=str), file=proc.stdin, flush=True)
                assert proc.stdout.readline().strip() == "ok"

            return send

    patch.setattr(fixture.paper, "PaperSession", Driver)
