"""One real freeze per synthetic lane. No prebuilt certificate or service activation."""

from dataclasses import replace
from pathlib import Path
import time

import pytest

from scripts.ops.offline_flat_originals_v1 import checked, digest, study
from scripts.ops.paper_evidence_v1 import service
from scripts.ops.solo_paper_v1 import certification as cert, common
from src.ops.filegate_recovery_authority_v1 import _signed
from tests.ops import test_paper_archive_v1 as a
from tests.ops import test_solo_issuance_v1 as issuance
from tests.ops.test_solo_issuance_v1 import setup as setup

pytestmark = pytest.mark.usefixtures("n1_path_reservation")
RETURN = "WINDOW_ENDED_BEFORE_FIRST_FILL"


def freeze(x, lane):
    pairs = []

    def deliver(y):
        pairs.append((y, issuance.issue(y)))

    pin = issuance.prepare(x, lane, deliver)
    ((y, receipt),) = pairs
    assert receipt["order"] == pin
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
    root, y.grant, closure, y.account = a.freeze_issued(x.trust, facts, 0, x.monkeypatch)
    y.capture = common.Capture(pin, closure)
    y.archive = root / "capture" / pin
    y.archive.chmod(0o700)
    y.target = y.archive / "host.json"
    assert not y.target.exists()
    y.claim = y.series / f"solo-certify-{lane}"
    y.close = y.account / "closeout.json"
    a.ctl.dump(y.close, dict(status=RETURN, authority="NONE", orders_sent=0, permits_created=0))
    with x.monkeypatch.context() as mp:
        mp.setattr(time, "time", lambda: x.start + 129)
        x.journal.change(x.run, lane, "STARTING", "RETURNED", reason=RETURN)
    y.state = replace(x.state, now=x.start + 130)
    y.calls = []
    return y


def certify(y, hook=lambda body: None):
    def sign(role):
        def answer(body):
            assert body["role"] == role
            y.calls.append((role, body.get("schema", "closure")))
            hook(body)
            return _signed(body, y.x.keys[role])

        return answer

    return cert.certify_once(
        y.case,
        y.capture,
        snapshot=lambda: y.state,
        producer_sign=sign("producer"),
        reviewer_sign=sign("reviewer"),
    )


def inspect(y):
    return cert.inspect_certificate(y.case, y.capture, snapshot=lambda: y.state)


@pytest.fixture
def frozen(setup):
    return freeze(setup, 2)


def test_close_and_cold_read(frozen):
    y = frozen
    publication = certify(y)
    assert y.calls == [
        ("producer", "solo.decision.v1"),
        ("reviewer", "solo.decision.v1"),
        ("producer", "closure"),
        ("producer", "offline_paper_end.v1"),
        ("reviewer", "closure"),
        ("reviewer", "offline_paper_end.v1"),
    ]
    before = issuance.fixtures.snapshot_files(y.x.root)
    assert inspect(y) == publication
    host = checked(y.target, publication["certificate"])
    assert host["authority"] == publication["authority"] == "NONE"
    assert host["status"] == "LEARNING_REVIEW_REQUIRED"
    assert host["host_fills"] == 0 and host["open_position"] is False
    assert host["order"] == y.capture.order and host["request"] == y.capture.closure
    assert (
        a.audit.certify(
            y.archive.parent.parent,
            y.grant,
            y.capture.closure,
            account_root=y.account,
            signatures=host["signatures"],
            end_signatures=host["end_signatures"],
        )
        == publication["certificate"]
    )
    with pytest.raises(ValueError, match="SOLO_EXISTS"):
        certify(y)
    assert len(y.calls) == 6 and issuance.fixtures.snapshot_files(y.x.root) == before


def shadow(x, lane):
    name = x.run.session(lane)
    account = x.receiver / name
    (account / "shadow").mkdir(parents=True)
    cfg = dict(
        session_id=name,
        lane=f"LANE_{lane}",
        authority="NONE",
        n5_source=dict(repository_sha=x.run.sha),
    )
    profile = a.manual.host.profile_path(account)
    profile.parent.mkdir(parents=True)
    a.ctl.dump(profile, cfg)
    binding = dict(
        config=cfg, profile_digest=a.manual.host.verify_profile(profile, cfg), dispatch_at=x.now
    )
    x.journal.change(x.run, lane, "QUEUED", "PREPARING")
    x.journal.change(x.run, lane, "PREPARING", "STARTING", binding=binding)
    facts = a.series.journal(x.run.id, x.run.sha, lane)
    a.series.claim(Path(x.trust["series"]), x.batch, facts, x.now)
    a.write_shadow(account / "shadow", facts)
    with x.monkeypatch.context() as mp:
        mp.setattr(time, "time", lambda: x.start + 129)
        x.journal.change(x.run, lane, "STARTING", "RETURNED", reason="DONE")


def shutdown(x):
    root = Path(x.trust["series"])
    markers = a.handover.markers(x.trust)
    (root / "shutdown").mkdir()
    for name, value in markers.items():
        a.ctl.save(root / "shutdown" / name, value)
    a.retain(
        root / "shutdown.json",
        dict(
            inventory=a.calendar.close(root, x.batch),
            markers={k: a.ctl.sha(v) for k, v in markers.items()},
            series=digest(x.trust),
            authority="NONE",
            automatic_followup=False,
        ),
    )


def test_pair_reaches_original_four_slot_review(setup, monkeypatch):
    x = setup
    shadow(x, 1)
    left = freeze(x, 2)
    shadow(x, 4)
    right = freeze(x, 5)
    jobs = {y.lane: (y.case, y.capture) for y in (left, right)}

    def pair(values):
        return cert.inspect_pair(values, snapshot=lambda: left.state)

    pins = {"2": certify(left)["certificate"]}
    with pytest.raises(ValueError, match="SOLO_PAIR"):
        pair({2: jobs[2]})
    with pytest.raises((ValueError, FileNotFoundError)):
        pair(jobs)
    pins["5"] = certify(right)["certificate"]
    with pytest.raises(ValueError, match="SOLO_PAIR"):
        pair({2: jobs[5], 5: jobs[2]})
    with pytest.raises(ValueError, match="SOLO_ISSUE"):
        pair(jobs | {2: (left.case, right.capture)})
    before = issuance.fixtures.snapshot_files(x.root)
    assert pair(jobs) == pins and pins["2"] != pins["5"]
    assert before == issuance.fixtures.snapshot_files(x.root)
    # A late withdrawal of the first slot must invalidate the pair.
    revoked = left.series / (left.capture.order + ".revoked")
    original = cert._inspect

    def withdraw(case, capture, current):
        result = original(case, capture, current)
        if case.slot == 5:
            revoked.touch()
        return result

    with monkeypatch.context() as mp:
        mp.setattr(cert, "_inspect", withdraw)
        with pytest.raises(ValueError, match="SOLO_REVOKED"):
            pair(jobs)
    revoked.unlink()
    # Only the existing offline fixture simulates stop, installation, and host status.
    shutdown(x)
    monkeypatch.setattr(
        a.manual.host, "read_completion", lambda lane, *args: RETURN if lane in (2, 5) else "DONE"
    )
    record = dict(trust=x.trust, preflight=dict(preview=x.pin))
    monkeypatch.setattr(time, "time", lambda: x.trust["review_at"])
    pin = service._review(record)
    report = checked(left.series / "review.json", pin)
    assert report["authority"] == "NONE" and report["automatic_followup"] is False
    assert set(report["slots"]) == {"1", "2", "4", "5"}
    for label, certificate in pins.items():
        row = report["slots"][label]
        assert row["certificate"] == certificate and row["terminal"] == RETURN
        assert row["learning"]["status"] == "MEASURED"
        assert row["learning"]["trained"] is False
        assert row["measured_fills"] == 0 and row["measured_open"] is False


def rewrite(path, value):
    path.unlink()
    return a.retain(path, value)


@pytest.mark.parametrize(
    "damage,reason",
    [
        ("source", "SOLO_SOURCE"),
        ("order", "ANCHOR"),
        ("uncertain", "TERMINAL"),
        ("dispatch", "DISPATCH"),
        ("run", "SOLO_SESSION"),
        ("time", "SOLO_RETURN"),
        ("blocked", "SOLO_RETURN"),
        ("permit", "SOLO_RETURN"),
        ("extra", "SOLO_CLOSURE"),
        ("withdraw", "SOLO_WITHDRAWN"),
        ("review", "SOLO_END"),
    ],
)
def test_refuse_before_signing(frozen, damage, reason):
    y = frozen
    if damage == "source":
        path = y.series / "slot-2" / "source.json"
        rewrite(path, dict(study.read_v1(path), paper_order="f" * 64))
    elif damage == "order":
        path = y.series / "paper-order-2.json"
        rewrite(path, dict(study.read_v1(path), request="e" * 64))
    elif damage in {"uncertain", "dispatch", "run", "time"}:
        with y.x.journal.transaction() as db:
            if damage == "uncertain":
                db.execute("update jobs set state='UNCERTAIN' where slot=2")
            elif damage == "dispatch":
                db.execute("update events set reason='MOVED' where slot=2 and state='STARTING'")
            elif damage == "run":
                db.execute("update runs set source='changed'")
            else:
                db.execute("update jobs set updated=? where slot=2", (y.x.now + 1,))
                db.execute(
                    "update events set at=? where slot=2 and state='RETURNED'", (y.x.now + 1,)
                )
    elif damage in {"blocked", "permit"}:
        close = common.read(y.close)
        close.update({"status": "BLOCKED"} if damage == "blocked" else {"permits_created": 1})
        a.ctl.dump(y.close, close)
    elif damage == "extra":
        path = y.archive / "closure-request.json"
        pin = rewrite(path, dict(study.read_v1(path), role="mandate"))
        y.capture = replace(y.capture, closure=pin)
    elif damage == "withdraw":
        y.state = replace(y.state, active_pin=None)
    elif damage == "review":
        y.state = replace(y.state, now=y.x.trust["review_at"])
    with pytest.raises(ValueError, match=reason):
        certify(y)
    assert not y.calls and not y.claim.exists() and not y.target.exists()


@pytest.mark.parametrize(
    "damage,reason",
    [
        ("revoke", "SOLO_REVOKED"),
        ("decision", "SOLO_CHANGED"),
        ("withdraw", "SOLO_WITHDRAWN"),
        ("clock", "SOLO_CLOCK"),
        ("expired", "SOLO_END"),
        ("close", "SOLO_CHANGED"),
        ("foreign", "SOLO_EXISTS"),
        ("wrong_subject", "SIGNATURE_SCOPE"),
        ("result", "ANCHOR"),
    ],
)
def test_recheck_at_last_signature(frozen, damage, reason):
    y = frozen

    def change(body):
        if len(y.calls) != 6:
            return
        assert body["schema"] == "offline_paper_end.v1"
        if damage == "revoke":
            (y.series / (y.capture.order + ".revoked")).touch()
        elif damage == "decision":
            a.ctl.dump(y.claim / "decisions.json", {})
        elif damage == "withdraw":
            y.state = replace(y.state, active_pin=None)
        elif damage == "clock":
            y.state = replace(y.state, now=y.state.now - 1)
        elif damage == "expired":
            y.state = replace(y.state, now=y.x.trust["review_at"])
        elif damage == "close":
            a.ctl.dump(y.close, dict(common.read(y.close), changed=True))
        elif damage == "foreign":
            y.target.write_bytes(b"existing")
        elif damage == "wrong_subject":
            body["count"] += 1
        elif damage == "result":
            path = y.archive / "0.result"
            rewrite(path, dict(study.read_v1(path), previous="b" * 64))

    with pytest.raises(ValueError, match=reason):
        certify(y, change)
    assert len(y.calls) == 6 and y.claim.exists()
    if damage == "foreign":
        assert y.target.read_bytes() == b"existing"
    else:
        assert not y.target.exists()


def test_no_host_signature_on_changed_original(frozen):
    y = frozen
    # Change the last derived mark and recalculate every dependent digest.
    path = y.archive / "1.packet"
    packet = study.read_v1(path)
    packet["point"]["mark"] = "999"
    head = rewrite(path, packet)
    result = study.read_v1(y.archive / "1.result")
    original = study.read_v1(y.archive / "1.input")
    original["market"]["mark"] = "999"
    result["input"] = rewrite(y.archive / "1.input", original)
    result["packet"] = head
    path = y.archive / "closure-request.json"
    closure = study.read_v1(path)
    closure["results"][1] = rewrite(y.archive / "1.result", result)
    closure["completion"]["head"] = head
    y.capture = replace(y.capture, closure=rewrite(path, closure))
    with pytest.raises(ValueError, match="REBUILD"):
        certify(y)
    assert y.calls == [("producer", "solo.decision.v1")]
    assert not y.target.exists()


def test_no_second_attempt_during_or_after_interruption(frozen):
    y = frozen

    def interrupt(body):
        if len(y.calls) == 3:
            with pytest.raises(FileExistsError):
                certify(y)
            raise InterruptedError

    with pytest.raises(InterruptedError):
        certify(y, interrupt)
    with pytest.raises(FileExistsError):
        certify(y)
    assert len(y.calls) == 3 and not y.target.exists()


def test_lost_reply_and_missing_certificate(frozen, monkeypatch):
    y = frozen
    retain = cert.retain

    def lost(path, value):
        retain(path, value)
        raise InterruptedError

    monkeypatch.setattr(cert, "retain", lost)
    with pytest.raises(InterruptedError):
        certify(y)
    assert inspect(y)["certificate"] == digest(study.read_v1(y.target))
    y.target.unlink()
    with pytest.raises(FileNotFoundError):
        inspect(y)
    with pytest.raises(FileExistsError):
        certify(y)
    assert len(y.calls) == 6 and not y.target.exists()


def test_readback_recomputes_report_and_checks_both_pairs(frozen):
    y = frozen
    certify(y)
    path = y.claim / "publication.json"
    original = study.read_v1(y.target)
    for field in ("signatures", "end_signatures"):
        for role in ("producer", "reviewer"):
            invalid = dict(original)
            invalid[field] = {k: v for k, v in original[field].items() if k != role}
            pin = rewrite(y.target, invalid)
            a.ctl.dump(path, dict(common.read(path), certificate=pin))
            with pytest.raises(ValueError, match="OFFLINE_FLAT_ROLES"):
                inspect(y)
    pin = rewrite(y.target, dict(original, net_booked="99"))
    a.ctl.dump(path, dict(common.read(path), certificate=pin))
    with pytest.raises(ValueError, match="SOLO_CERTIFICATE"):
        inspect(y)
    assert study.read_v1(y.target)["net_booked"] == "99"
