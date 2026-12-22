import json
from datetime import datetime, timezone
from types import SimpleNamespace
import plistlib
import pytest
from scripts.ops.autonomy_control_v1 import steuerung as ctl, aufsicht
from scripts.ops.scheduled_test_slots_v1 import __main__ as receiver, journal


def test_paper_only_restart_and_no_missing_plan_fallback(tmp_path, monkeypatch):
    rev = "d" * 40
    root = tmp_path / "receiver"
    root.mkdir()
    monkeypatch.setattr(receiver.manual, "BASE", tmp_path)
    (tmp_path / "autonomy-v1").mkdir()
    (tmp_path / "autonomy-v1/enabled.json").touch()

    def choose():
        return receiver.requested_slots(SimpleNamespace(root=root), SimpleNamespace(sha=rev))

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
    mgr.configure(item, data, rev)
    calls = []
    monkeypatch.setattr(ctl, "command", lambda *a: calls.append(str(a)))
    mgr.start()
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
        calendar=[dict(shadow=w(start), funding_due=start + 13000)],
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


def test_registered_campaign_cold_reviewer_through_paper(tmp_path, monkeypatch):
    from tests.ops import test_double_play_study_paper_v1 as fixture
    from scripts.ops.autonomy_control_v1 import studien, pruefung

    proof = fixture.study.proof.__wrapped__()

    class Sample(fixture.SignedSeries):
        def enroll(self):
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
                requests=str(requests),
            )
            self.campaign = studien.Campaign(cfg, self.d.receiver)
            self.bridge = pruefung.Bridge(self.campaign)
            self.d = self.campaign.directory
            self.exchange = fixture.peer.Exchange(self.d, self.sign("producer"), self.notify, 3)
            self.steps = []
            import sqlite3

            q = journal.Journal(self.d.receiver)
            with sqlite3.connect(q.db) as db:
                db.executescript(journal.SCHEMA)
                db.execute("INSERT INTO host VALUES(?,?,?)", (str(q.root), 285, 60))
            ctl.dump(
                q.root / "active-slots.json",
                dict(revision=self.rule["revision"], slots=[1, 2, 4, 5]),
            )
            monkeypatch.setattr(studien, "enrollment", lambda *a: self.campaign)
            # Scale down the regular duration for the existing synthetic 200-second block.
            monkeypatch.setattr(studien, "DURATION", 1)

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
                    response = receiver._apply_poll(
                        q, run.sha, None, None, dict(workflow_runs=[item])
                    )
                    assert response[run.id] == state
                    plan = q.plan(run)
                    assert plan["requested"] == [1, 2, slot] and plan["state"] == "NOT_REQUESTED"
                    host._recovery_guard(q, run, plan)
                cfg = dict(session_id=session, native_instrument_id=self.p["request"]["instrument"])

                def prepare():
                    return studien.prepared(q, run, slot, cfg, q.root / session)

                with pytest.raises(ValueError, match="STUDY_WAIT_SELECTION"):
                    prepare()
                assert (
                    self.bridge.supply_once(lambda *a: self.ready, self.sign("producer"))
                    == "PUBLISHED"
                )
                with pytest.raises(ValueError, match="STUDY_WAIT_SELECTION"):
                    prepare()
                assert isinstance(self.bridge.review_once(self.sign("reviewer")), dict)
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
            if self.ack["witness_before_ns"]:
                assert isinstance(self.bridge.review_once(self.sign("reviewer")), dict)
            self.steps.append(self.ack["step"])
            return self.ack

    series = Sample(tmp_path, monkeypatch)
    fixture.complete(series, monkeypatch, proof)
    assert series.steps[:6] == [
        "REGISTER",
        "SHADOW_BIND",
        "SHADOW_COMMIT",
        "SHADOW_OUTCOME",
        "PAPER_BIND",
        "PAPER_EVENT",
    ]
    assert series.adapter.done and series.campaign.snapshot()["head"] == series.adapter.head
    ctl.dump(tmp_path / "checkpoint" / (series.key + ".json"), dict(digest="0" * 64))
    with pytest.raises(ValueError, match="REVOCATION"):
        fixture.study.c.review.rule(series.p, series.d, fixture.study.c.registration.time_ns())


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


def test_followup_from_closed_research_to_second_decision(tmp_path, monkeypatch):
    from tests.ops import test_double_play_research_v1 as fixture
    from scripts.ops.autonomy_control_v1 import studien, folge
    from src.experiments.double_play_comparison_lock_v1 import digest, sealed

    # Short synthetic slots only. Production scheduling keeps its native 7200 seconds.
    monkeypatch.setattr(folge, "DURATION", 1)

    class Plain(fixture.Prevent):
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
    cfg["max_blocks"] = n
    assert aufsicht.study_state(reopen(), 0) == {"STUDY_AWAITING_SUCCESSOR"}
    for _ in range(2):
        assert reopen().progress()["followup"] == "WAIT_ORIGINAL_WINDOWS"
    (path,) = list((req / "followup").iterdir())
    demand = json.loads(path.read_bytes())["value"]
    assert demand["requirements"]["total"] == n
    draft = fixture.future(s.p, n)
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
    s.issue("drafts", path.stem, dict(demand=digest(demand), draft=draft))
    assert reopen().progress()["followup"] == "WAIT_MANDATE"
    (packet,) = list((req / "approval").iterdir())
    child = json.loads(packet.read_bytes())["value"]
    key = digest(child)
    s.issue("programs", key, sealed(child))
    s.issue("orders", key, dict(s.order, study=key, reviewer=child["reviewer"], through_ns=end))
    status = dict(s.status, terms=ref, study=key, expires_ns=end)
    s.issue("status", key, status)
    ctl.dump(cp / (key + ".json"), dict(digest=digest(status)))
    s.clock[0] = 7000
    assert reopen().progress()["step"] == "REGISTER"
    s.clock[0] = 7001
    assert reopen().progress()["step"] == "SHADOW_BIND"
    assert reopen().key == key
    with fixture.control.store.reader(s.root) as db:
        assert db.execute(
            "SELECT study FROM used_v1 WHERE kind='followup' AND value=?", (report["sha256"],)
        ).fetchall() == [(key,)]


def test_replicated_paper_reader_withdrawal_and_paired_path(tmp_path, monkeypatch):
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

    # This fixture has a genuine numerical conclusion but no closed study database.
    monkeypatch.setattr(papiermodell.loop, "_study_report", lambda *a, **kw: (old, report, 1))
    monkeypatch.setattr(papiermodell.study.registration, "time_ns", lambda: 7200 * 10**9)
    bridge = pruefung.Bridge(c)
    grant()
    with pytest.raises(ValueError, match="TRIAL_EXPOSURE"):
        bridge.exchange()
    for row in rows:
        row["sides"] = ["LONG", "SHORT"]
    result = research.selection.select(plan, panel, rows, models, True)
    report = conclude()
    grant()
    exchange = bridge.exchange()

    def observe(session, decision):
        forecast = dict(status="FROZEN", models=models["sha256"], choices=dict(sgd="CLOSE"))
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
        observations=dict(sgd=dict(path=["CLOSE"], terminal_net="1/2")),
        accounts=dict(TURN="1/4"),
    )
    assert bridge.comparison.compare(row)["delta"] == "1/4"
    assert observe("b", "next")["method"] == "sgd"
    signed.latest = digest("withdrawn")
    assert observe("b", "last")["choice"] == "TURN"
    assert (
        bridge.comparison.compare(dict(row, session="b", decisions=["next", "last"]))["status"]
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
    head = fixture.digest("head")
    public = dict(rule=fixture.digest("rule"), producer=fixture.digest("producer"))
    cfg = dict(requests=str(tmp_path), timeout=4)
    for name in ("producer", "signatures", "frame"):
        (tmp_path / name).mkdir()
    campaign = SimpleNamespace(directory=signed.d, key=fixture.digest(public), cfg=cfg, p=public)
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
