"""Inert series and a separate disposable installation. No launch or transport."""

from pathlib import Path
from types import SimpleNamespace as NS
import pytest

from tests.ops import test_paper_progression_v1 as chain, test_paper_rollback_v1 as rollback

a, p = chain.a, chain.p
m, h, ctl = a.maintenance, a.handover, a.ctl


def setup_case(tmp_path, monkeypatch, count=1):
    installation = tmp_path / "installation"
    installation.mkdir(mode=0o700)
    source = tmp_path / "study"
    source.mkdir(mode=0o700)
    job = rollback.prepare(installation, monkeypatch, study=source)
    original = a.generation
    stopped = m.stopped

    def generation(*args, **kwargs):
        template = original(*args, **kwargs)
        template["package"].update(digest=job.package)
        template["package"]["from"] = ctl.fingerprint({k: job.old[k] for k in ctl.files()})
        template["receiver_sha256"] = ctl.sha(job.new["receiver_host.py"])
        return template

    monkeypatch.setattr(a, "generation", generation)
    args, kw, keys = chain.scenario(source, monkeypatch, count=count, revision="b" * 40)
    refs, preview, pin = args
    monkeypatch.setattr(m, "stopped", stopped)
    # Use the completed study journal with the installed receiver and two paused roles.
    for folder in (ctl.receiver, ctl.learning):
        ctl.save(folder / "PAUSE", b"paused")
    for name in ("controller.lock", "host-budget.lock"):
        ctl.save(ctl.directory / name, b"")
    for name in ("active-slots.json", "receiver_host.py"):
        ctl.save(ctl.files()[name], job.new[name])
    # Historical incident, executable checkout and remote head are fixture boundaries.
    monkeypatch.setattr(m.incident, "read_terminal", lambda *args: None)
    monkeypatch.setattr(h, "check_installation", lambda *args: None)
    monkeypatch.setattr(ctl, "head", lambda: "b" * 40)
    monkeypatch.setattr(ctl, "validate", lambda *args: job.new)
    monkeypatch.setattr(h, "time", a.time.time)
    checkout = source / "checkout"
    checkout.mkdir()
    monkeypatch.chdir(checkout)
    note = p.propose(*args, **kw)
    options = dict(
        anchors=kw["anchors"],
        review=dict(refs=refs, at=kw["at"], prior=kw["prior"], signatures=a.sign(keys, note)),
        issued=kw["at"],
        directory=job.directory,
        confirmation=job.options["transaction"],
        controller=job.options["controller"],
        journal_pin=h.journal(),
    )
    return NS(job=job, root=source, preview=preview, pin=pin, note=note, keys=keys, options=options)


@pytest.mark.parametrize("count", [1, 2])
def test_review_only(tmp_path, monkeypatch, count):
    case = setup_case(tmp_path, monkeypatch, count)
    args = case.preview, case.pin
    before = chain.snapshot(tmp_path)
    body = p.handover_request(*args, **case.options)
    proof = p.verify_handover(*args, **case.options, endorsement=a.sign(case.keys, body))
    assert proof["handover"] == a.digest(body)
    assert proof["assessment"] == a.digest(case.note)
    assert proof["authority"] == "NONE" and proof["automatic_followup"] is False
    assert chain.snapshot(tmp_path) == before and not case.job.launch.actions


def test_separate_signatures(tmp_path, monkeypatch):
    case = setup_case(tmp_path, monkeypatch)
    args = case.preview, case.pin
    options = case.options
    body = p.handover_request(*args, **options)
    assert body["accepted"]["journal"] == options["journal_pin"]
    assert body["accepted"]["installed"] == ctl.fingerprint(case.job.new)
    assert body["guard"] == h.timers(a.checked(case.preview / "preview.json", case.pin)["trust"])
    initial = chain.snapshot(tmp_path)
    for endorsement, code in (
        (None, "HANDOVER_SIGNATURES"),
        (options["review"]["signatures"], "SIGNATURE_SCOPE"),
        (a.sign(case.keys, body, ("producer", "reviewer")), "ROLES"),
        (a.sign(case.keys, dict(body, automatic_followup=True)), "SIGNATURE_SCOPE"),
        (
            a.sign(case.keys, dict(body, accepted=dict(body["accepted"], journal="0" * 64))),
            "SIGNATURE_SCOPE",
        ),
    ):
        with pytest.raises(ValueError, match=code):
            p.verify_handover(*args, **options, endorsement=endorsement)
    for change, code in (
        (dict(review=dict(options["review"], signatures=None)), "HANDOVER_REVIEW"),
        (
            dict(review=dict(options["review"], signatures=a.sign(case.keys, body))),
            "SIGNATURE_SCOPE",
        ),
        (dict(issued=options["issued"] - 1), "HANDOVER_REVIEW"),
        (dict(issued=options["issued"] + 1), "HANDOVER_REVIEW"),
        (dict(journal_pin="0" * 64), "JOURNAL_CHANGED"),
        (dict(confirmation="0" * 64), "ANCHOR"),
    ):
        with pytest.raises(ValueError, match=code):
            p.handover_request(*args, **dict(options, **change))
    assert chain.snapshot(tmp_path) == initial and not case.job.launch.actions


def test_registration_stays_closed(tmp_path, monkeypatch):
    case = setup_case(tmp_path, monkeypatch)
    args = case.preview, case.pin
    options = case.options
    body = p.handover_request(*args, **options)
    receipt = p.verify_handover(*args, **options, endorsement=a.sign(case.keys, body))
    assert receipt["status"] == "PAUSED_HANDOVER_REVIEWED"
    # Same installation, keys and preview. The original first-key gate still applies.
    with pytest.raises(ValueError, match="SCOPE"):
        a.supervisor.register(
            *args, **{k: v for k, v in options.items() if k not in ("review", "issued")}
        )
    assert not list((case.root / "supervisor-1").iterdir())
    assert not list((case.root / "series-1").iterdir())
    assert not case.job.launch.actions


def test_paused_or_refused(tmp_path, monkeypatch):
    import fcntl
    from scripts.ops.paper_evidence_v1 import service

    case = setup_case(tmp_path, monkeypatch)
    args = case.preview, case.pin
    body = p.handover_request(*args, **case.options)
    endorsement = a.sign(case.keys, body)

    def verify():
        return p.verify_handover(*args, **case.options, endorsement=endorsement)

    with (ctl.directory / "host-budget.lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(BlockingIOError):
            verify()
    for path, reason in (
        (ctl.directory / "transaction.json", "HANDOVER_SCOPE"),
        (ctl.directory / "enabled.json", "ACTIVE"),
        (ctl.agents / (service.LABEL + ".plist"), "TIMER"),
        (case.job.directory / "rollback-started.json", "ROLLBACK"),
        (case.preview / (a.digest(body) + ".revoked"), "REVOKED"),
        (case.root / "series-0" / (a.digest(case.note) + ".revoked"), "REVOKED"),
    ):
        path.touch()
        with pytest.raises(ValueError, match=reason):
            verify()
        assert path.exists()
        path.unlink()
    assert verify()["handover"] == a.digest(body)
    assert not case.job.launch.actions


@pytest.mark.parametrize(
    "change,code",
    [
        ("clock", "PACKAGE"),
        ("receiver", "INSTALLATION"),
        ("review", "FileNotFound"),
        ("head", "PACKAGE"),
        ("busy", "OCCUPIED"),
    ],
)
def test_changes_during_remote_check(tmp_path, monkeypatch, change, code):
    case = setup_case(tmp_path, monkeypatch)
    args = case.preview, case.pin
    body = p.handover_request(*args, **case.options)
    calls = []

    def changed():
        calls.append(True)
        if change == "clock":
            monkeypatch.setattr(h, "time", lambda: body["batch"]["opens"])
        elif change == "receiver":
            ctl.save(ctl.receiver / "receiver_host.py", b"changed")
        elif change == "review":
            (case.root / "series-0" / "review.json").unlink()
        elif change == "busy":
            (case.root / "supervisor-1" / "owner.json").touch()
        elif change == "head":
            return "a" * 40
        return "b" * 40

    monkeypatch.setattr(ctl, "head", changed)
    with pytest.raises(
        FileNotFoundError if code == "FileNotFound" else ValueError,
        match=None if code == "FileNotFound" else code,
    ):
        p.verify_handover(*args, **case.options, endorsement=a.sign(case.keys, body))
    assert calls == [True] and not case.job.launch.actions


def cold(case):
    opts = case.options
    return h.acceptance(
        case.job.directory, opts["confirmation"], opts["controller"], opts["journal_pin"]
    )


def test_projection_and_reversal_agree(tmp_path, monkeypatch):
    case = setup_case(tmp_path, monkeypatch)
    job = case.job
    prior = chain.snapshot(tmp_path)
    accepted = cold(case)
    assert accepted["installed"] == ctl.fingerprint(job.new)
    assert accepted["package"] == job.package
    assert accepted["authority"] == "NONE"
    plan = m.rollback_plan(
        job.directory, **dict(job.options, journal_pin=case.options["journal_pin"])
    )
    assert plan["source"] == accepted["installed"]
    assert plan["target"] == ctl.fingerprint(job.old)
    assert plan["transaction"] == accepted["transaction"]
    assert prior == chain.snapshot(tmp_path) and not job.launch.actions


@pytest.mark.parametrize(
    "change", ["installed", "package", "journal", "backup", "rollback", "manifest", "candidate"]
)
def test_changed_during_cold_inspection(tmp_path, monkeypatch, change):
    case = setup_case(tmp_path, monkeypatch)
    job = case.job
    called = []

    def drift(*args):
        called.append(True)
        if change == "journal":
            monkeypatch.setattr(h, "journal", lambda: "0" * 64)
            return
        if change == "rollback":
            (job.directory / "rollback-started.json").touch()
            return
        if change == "installed":
            path = ctl.files()["active-slots.json"]
        elif change == "package":
            path = case.root / "package/lieferkontrolle.py"
        elif change == "manifest":
            path = job.directory / "manifest.json"
        else:
            path = job.directory / change / "receiver_host.py"
        assert path.is_relative_to(tmp_path) and path.is_file()
        ctl.save(path, b"{}")

    monkeypatch.setattr(h, "check_installation", drift)
    with pytest.raises(ValueError):
        cold(case)
    assert called == [True] and not job.launch.actions


def test_reject_inconsistent_but_pinned_plan(tmp_path, monkeypatch):
    case = setup_case(tmp_path, monkeypatch)
    job = case.job
    d = job.directory
    original = m.checked(d / "complete.json", case.options["confirmation"])
    for change in (
        dict(stopped=False),
        dict(authority="APPLY"),
        dict(roles=[ctl.labels[3]]),
        dict(files=original["plan"]["files"][:-1] + [original["plan"]["files"][0]]),
    ):
        altered = dict(original, plan=dict(original["plan"], **change))
        (d / "complete.json").unlink()
        case.options["confirmation"] = m.retain(d / "complete.json", altered)
        ctl.dump(d / "manifest.json", altered)
        before = chain.snapshot(tmp_path)
        with pytest.raises(ValueError, match="INSTALLATION"):
            cold(case)
        assert before == chain.snapshot(tmp_path) and not job.launch.actions


def test_changed_monitor_rejected_before_package_read(tmp_path, monkeypatch):
    case = setup_case(tmp_path, monkeypatch)
    monitor = case.job.directory / "candidate" / (ctl.labels[-1] + ".plist")
    ctl.save(monitor, monitor.read_bytes() + b" ")
    monkeypatch.setattr(ctl, "payload", lambda folder: pytest.fail("unverified package path"))
    with pytest.raises(ValueError, match="INSTALLATION"):
        cold(case)
    assert not case.job.launch.actions
