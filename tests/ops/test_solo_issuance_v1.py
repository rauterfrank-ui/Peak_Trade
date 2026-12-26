"""Feed the actual pre-dispatch request and read back the issuer's exact grant offline."""

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace as NS
import time

import pytest

from scripts.ops import offline_flat_originals_v1 as originals
from scripts.ops import offline_solo_roles_v1 as roles
from scripts.ops import solo_paper_v1 as services
from scripts.ops.offline_flat_originals_v1 import digest, study
from scripts.ops.solo_paper_v1 import common, issuance
from src.ops.filegate_recovery_authority_v1 import _signed
from tests.ops import test_paper_archive_v1 as a
from tests.ops import test_solo_paper_services_v1 as fixtures

pytestmark = pytest.mark.usefixtures("n1_path_reservation")


@pytest.fixture
def setup(tmp_path, monkeypatch):
    tmp_path = tmp_path / "study"
    tmp_path.mkdir(mode=0o700)
    fixtures.block_network(monkeypatch)
    sources, start = fixtures.publish_inputs(tmp_path, monkeypatch)
    receiver = tmp_path / "receiver" / "receiver"
    check_installation = a.s.check_installation
    original = a.generation

    def generation(*args, **kw):
        result = original(*args, **kw)
        result["receiver_sha256"] = issuance.rehearsal_receiver(receiver)
        return result

    monkeypatch.setattr(a, "generation", generation)
    _, keys, _ = a.build(
        tmp_path, monkeypatch, completed=0, revision=fixtures.ranked.revision, sources=sources
    )
    preview = tmp_path / "preview-0"
    packet = study.read_v1(preview / "preview.json")
    trust = packet["trust"]
    pin = digest(packet)
    batch = trust["batch"]
    journal = a.manual.Journal(receiver)
    now = start + 1
    monkeypatch.setattr(time, "time", lambda: now)
    monkeypatch.setattr(a.scope, "time", lambda: now)
    with journal.transaction() as db:
        a.manual._request(db, journal, batch["key"], trust["revision"], True)
    run = a.manual.checked(batch["run"], trust["revision"])
    roster = roles.roster(
        owner="a" * 64,
        revision=run.sha,
        plan=common.plan(pin, 63, 63),
        keys=trust["keys"],
        programs={r: digest(r) for r in keys},
        starts=start - 100,
        expires=start + 12000,
    )
    state = roles.Snapshot(
        roles.fingerprint(roster), run.sha, roster["plan"], roster["programs"], now
    )
    return NS(
        check_installation=check_installation,
        sources=sources,
        start=start,
        receiver=receiver,
        keys=keys,
        preview=preview,
        trust=trust,
        pin=pin,
        batch=batch,
        journal=journal,
        now=now,
        run=run,
        roster=roster,
        state=state,
        monkeypatch=monkeypatch,
        root=tmp_path,
    )


def prepare(x, lane, deliver):
    """Tap the pin returned by the real request writer, before any signer sees the file."""
    name = x.run.session(lane)
    (x.receiver / name).mkdir(mode=0o700)
    profile = a.manual.host.profile_path(x.receiver / name)
    profile.parent.mkdir(parents=True)
    cfg = a.manual.host.selection(x.run, lane, x.sources)
    a.ctl.dump(profile, cfg)
    identity = a.manual.host.verify_profile(profile, cfg)
    x.journal.change(x.run, lane, "QUEUED", "PREPARING")
    y = NS(
        x=x,
        lane=lane,
        profile=profile,
        cfg=cfg,
        identity=identity,
        state=x.state,
        series=Path(x.trust["series"]),
        calls=[],
    )
    y.folder = Path(x.trust["candidates"][str(lane)][0]["archive"]) / "requests" / name
    y.claim = y.series / f"solo-issue-{lane}"
    y.release = y.folder / "release.json"
    original = originals.retain

    def retain(path, value):
        pin = original(path, value)
        if path == y.folder / "request.json":
            y.case = common.Case(x.roster, x.preview, x.pin, x.receiver, lane, x.run, pin, 63, 63)
        return pin

    with x.monkeypatch.context() as mp:
        mp.setattr(originals, "retain", retain)
        mp.setattr(time, "sleep", lambda delay: deliver(y))
        return a.scope.prepare_order(x.journal, x.run, lane, cfg, identity, x.now + 3600)


def issue(y, hook=lambda body: None):
    def signer(role):
        def sign(body):
            assert body["role"] == role
            y.calls.append((role, body["schema"]))
            hook(body)
            return _signed(body, y.x.keys[role])

        return sign

    return issuance.issue_once(
        y.case,
        snapshot=lambda: y.state,
        mandate_sign=signer("mandate"),
        reviewer_sign=signer("reviewer"),
    )


@pytest.fixture
def waiting(setup):
    class Pending(Exception):
        pass

    def suspend(y):
        raise Pending(y)

    with pytest.raises(Pending) as caught:
        prepare(setup, 2, suspend)
    return caught.value.args[0]


def test_two_requests_and_capture(setup):
    x = setup
    for lane in (2, 5):
        completed = []

        def deliver(y):
            completed.append((y, issue(y)))

        pin = prepare(x, lane, deliver)
        ((y, receipt),) = completed
        assert y.calls == [
            (role, stage)
            for stage in ("solo.decision.v1", "offline_paper_collection.v1")
            for role in ("mandate", "reviewer")
        ]
        assert receipt["order"] == pin
        assert study.read_v1(y.series / f"paper-order-{lane}.json")["order"] == pin
        assert x.journal.job(x.run, lane)["state"] == "PREPARING"
        x.journal.change(
            x.run,
            lane,
            "PREPARING",
            "STARTING",
            binding=dict(config=y.cfg, profile_digest=y.identity, dispatch_at=x.now),
        )
        facts = a.series.journal(x.run.id, x.run.sha, lane)
        facts["paper_order"] = pin
        a.series.claim(y.series, x.batch, facts, x.now)
        a.capture_issued(x.trust, facts, x.keys, 0, x.monkeypatch)
        folder = y.folder.parent.parent / "capture" / pin
        folder.chmod(0o700)
        closure = study.read_v1(folder / "closure-request.json")
        late = replace(x.state, now=x.start + 130)
        assert issuance.inspect_issue(y.case, snapshot=lambda: late) == receipt
        proofs, report = services.assess_capture(
            y.case,
            common.Capture(pin, digest(closure)),
            receipt["approvals"],
            snapshot=lambda: late,
            producer_sign=lambda body: _signed(body, x.keys["producer"]),
            reviewer_sign=lambda body: _signed(body, x.keys["reviewer"]),
        )
        assert report["signatures"] == digest(proofs)
        assert report["evidence"]["order"] == pin
        assert report["authority"] == "NONE"
        x.journal.change(x.run, lane, "STARTING", "RETURNED", reason="DONE")


def inspect(y):
    return issuance.inspect_issue(y.case, snapshot=lambda: y.state)


def test_one_only_even_after_lost_release(waiting):
    y = waiting
    receipt = issue(y)
    before = fixtures.snapshot_files(y.x.root)
    assert inspect(y) == receipt
    with pytest.raises(ValueError, match="SOLO_STOPPED"):
        issue(y)
    assert before == fixtures.snapshot_files(y.x.root)
    y.release.unlink()
    with pytest.raises(FileExistsError):
        issue(y)
    with pytest.raises(ValueError, match="SOLO_FILE"):
        inspect(y)
    assert len(y.calls) == 4 and not y.release.exists()


def test_competing_delivery(waiting):
    from concurrent.futures import ThreadPoolExecutor

    y = waiting

    def race(body):
        if len(y.calls) == 1:
            with ThreadPoolExecutor(max_workers=1) as pool, pytest.raises(FileExistsError):
                pool.submit(issue, y).result(timeout=10)

    assert issue(y, race) == inspect(y)
    assert len(y.calls) == 4


def test_after_publication_lost_reply(waiting, monkeypatch):
    y = waiting
    write = issuance.write

    def interrupt(folder, name, value):
        write(folder, name, value)
        if name == "release.json":
            raise InterruptedError

    monkeypatch.setattr(issuance, "write", interrupt)
    with pytest.raises(InterruptedError):
        issue(y)
    assert inspect(y)["order"] == digest(common.read(y.release)["order"])
    with pytest.raises(ValueError, match="SOLO_STOPPED"):
        issue(y)
    assert len(y.calls) == 4


def test_interrupted_before_publication(waiting):
    y = waiting

    def interrupt(body):
        if len(y.calls) == 4:
            raise InterruptedError

    with pytest.raises(InterruptedError):
        issue(y, interrupt)
    assert (y.claim / "intent.json").exists() and not y.release.exists()
    with pytest.raises(FileExistsError):
        issue(y)
    assert len(y.calls) == 4


@pytest.mark.parametrize(
    "damage,reason",
    [
        ("pause", "STOPPED"),
        ("closed", "STOPPED"),
        ("withdraw", "WITHDRAWN"),
        ("timeout", "SOLO_EXPIRED"),
        ("stale", "RANKED_SLOT_CAP23_OUTSIDE_SELECTION_WINDOW"),
        ("profile", "PROFILE"),
        ("revoke", "REVOKED"),
        ("blocked", "PREPARING"),
        ("decisions", "CHANGED"),
        ("program", "CHANGED"),
        ("replace", "STOPPED"),
        ("request", "ANCHOR"),
    ],
)
def test_changed_during_second_order_signature(waiting, damage, reason):
    y = waiting

    def alter(body):
        if len(y.calls) != 4:
            return
        assert body["schema"] == "offline_paper_collection.v1"
        if damage == "pause":
            (y.x.receiver.parent / "PAUSE").touch()
        elif damage == "closed":
            (y.series / "closed.json").touch()
        elif damage == "withdraw":
            y.state = replace(y.state, active_pin=None)
        elif damage == "timeout":
            y.state = replace(y.state, now=y.x.run.created + 3600)
        elif damage == "stale":
            until = common.proposal(y.case, y.state.now)["selection_until"]
            assert until + 1 < y.x.run.created + 3600
            y.state = replace(y.state, now=int(until) + 1)
        elif damage == "profile":
            a.ctl.dump(y.profile, dict(y.cfg, lane="LANE_3"))
        elif damage == "revoke":
            order = {k: v for k, v in body.items() if k != "role"}
            (y.series / (digest(order) + ".revoked")).touch()
        elif damage == "blocked":
            y.x.journal.change(y.x.run, y.lane, "PREPARING", "BLOCKED")
        elif damage == "decisions":
            a.ctl.dump(y.claim / "decisions.json", {})
        elif damage == "program":
            y.state = replace(y.state, programs={})
        elif damage == "replace":
            y.release.write_bytes(b"foreign")
        elif damage == "request":
            path = y.folder / "request.json"
            req = study.read_v1(path)
            path.unlink()
            originals.retain(path, dict(req, requested=req["requested"] + 0.01))

    with pytest.raises(ValueError, match=reason):
        issue(y, alter)
    assert len(y.calls) == 4
    if damage == "replace":
        assert y.release.read_bytes() == b"foreign"
    else:
        assert not y.release.exists()


def test_new_signed_grant_cannot_replace_first(waiting):
    y = waiting
    issue(y)
    grant = common.read(y.release)
    y.state = replace(y.state, now=y.state.now + 1)
    order = dict(grant["order"], issued=y.state.now)
    a.ctl.dump(y.release, dict(order=order, signatures=a.sign(y.x.keys, order)))
    with pytest.raises(ValueError, match="SOLO_PUBLICATION"):
        inspect(y)


def test_reviewer_cannot_change_order(waiting):
    y = waiting

    def change(body):
        if len(y.calls) == 4:
            body["arm"] = "before"

    with pytest.raises(ValueError, match="SIGNATURE_SCOPE"):
        issue(y, change)
    assert not y.release.exists()


def test_rollback_between_decisions(waiting):
    y = waiting
    y.state = replace(y.state, now=y.state.now + 1)

    def rollback(body):
        if len(y.calls) == 2:
            y.state = y.x.state

    with pytest.raises(ValueError, match="SOLO_CLOCK"):
        issue(y, rollback)
    assert not y.release.exists()


def test_other_receiver_and_real_installation_refused(waiting, monkeypatch):
    y = waiting
    with monkeypatch.context() as mp:
        mp.setattr(issuance, "rehearsal_receiver", lambda root: "e" * 64)
        with pytest.raises(ValueError, match="SOLO_ISOLATION"):
            issue(y)
    assert not y.calls and not y.claim.exists()
    issue(y)
    # Exercise the unmodified installation check against the inert receiver descriptor.
    receiver = y.x.root / "receiver_stub"
    receiver.write_bytes(
        a.manual.encode(
            dict(schema="solo.offline_receiver.v1", root=str(y.x.receiver), authority="NONE")
        ).encode()
    )
    assert a.ctl.sha(receiver.read_bytes()) == y.x.trust["receiver_sha256"]
    with pytest.raises(ValueError, match="REVISION"):
        y.x.check_installation(receiver, y.x.root, y.x.run.sha, y.x.trust["receiver_sha256"])


def test_wrong_roster_even_if_approved(waiting):
    y = waiting
    keys = y.x.roster["keys"]
    other = dict(y.x.roster, keys=dict(keys, producer=keys["mandate"], mandate=keys["producer"]))
    y.case = replace(y.case, roster=other)
    y.state = replace(y.state, active_pin=roles.fingerprint(other))
    with pytest.raises(ValueError, match="SOLO_ISOLATION"):
        issue(y)
    assert not y.calls and not y.claim.exists()


def test_refuse_new_authority_or_testnet(waiting):
    y = waiting
    original = y.case
    for changes in (
        dict(slot=3),
        dict(slot=4),
        dict(slot=5),
        dict(request_pin="c" * 64),
        dict(roster=dict(original.roster, automatic_followup=True)),
        dict(roster=dict(original.roster, authority="LIVE")),
    ):
        y.case = replace(original, **changes)
        with pytest.raises((ValueError, FileNotFoundError)):
            issue(y)
    assert not y.calls and not y.release.exists()


def test_release_created_at_publish_boundary_is_not_replaced(waiting, monkeypatch):
    y = waiting
    write = issuance.write

    def conflict(folder, name, value):
        if name == "release.json":
            y.release.write_bytes(b"already present")
        write(folder, name, value)

    monkeypatch.setattr(issuance, "write", conflict)
    with pytest.raises(FileExistsError):
        issue(y)
    assert y.release.read_bytes() == b"already present"


def test_aborted_before_first_signature(waiting, monkeypatch):
    y = waiting
    with monkeypatch.context() as mp:

        def fail(*args):
            raise OSError("no space")

        mp.setattr(issuance, "write", fail)
        with pytest.raises(OSError, match="no space"):
            issue(y)
    with pytest.raises(FileExistsError):
        issue(y)
    assert not y.calls and not y.release.exists()
