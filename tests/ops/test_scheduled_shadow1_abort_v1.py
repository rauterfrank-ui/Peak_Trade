"""Shadow 1 can end its own reservation in the scheduler, never a trade or learning case."""

from dataclasses import replace
import fcntl
import json
from hashlib import sha256
from types import SimpleNamespace
import sqlite3
import time

import pytest

from scripts.ops import admit_scheduled_learning_v1 as a, admit_slot_economics_v1 as b
from scripts.ops.scheduled_test_slots_v1 import host, journal, shadow1_abort as abort


@pytest.fixture
def case(tmp_path, monkeypatch):
    base = tmp_path.resolve()
    q = journal.Journal(base / "receiver")
    # Backdate only the isolated test host so the complete event clock is ordered.
    now = int(time.time())
    with monkeypatch.context() as m:
        m.setattr(journal, "time", SimpleNamespace(time=lambda: now - 60))
        q.initialize(3600)
    run = journal.Run(101, "a" * 40, now - 30, 1)
    q.enqueue(run)
    approval = host.LocalApproval("op", "owner")
    root = q.root / run.session(1)
    evidence = abort.shadow_evidence(root, 1)
    evidence.mkdir(parents=True)
    for lock in [q.root / "slot-1.lock", root / "Steuerung" / root.name / "start.lock"]:
        lock.parent.mkdir(parents=True, exist_ok=True)
        lock.touch()
    cfg = dict(
        session_id=root.name,
        lane="LANE_1",
        surface="SHADOW",
        authority="NONE",
        canonical_instrument_id="instrument",
        native_instrument_id="native",
        n5_source=dict(repository_sha=run.sha),
    )
    binding = dict(config=cfg, dispatch_at=now - 20)
    for i in journal.SURFACES:
        q.change(run, i, "QUEUED", "PREPARING")
        q.change(run, i, "PREPARING", "STARTING", binding=binding if i == 1 else None)
        q.change(run, i, "STARTING", "UNCERTAIN", reason="SLOT_EXIT")
    root.with_suffix(".json").write_text(json.dumps(cfg))
    (root / "LANE_1").mkdir()
    (root / "LANE_1/slot.json").write_text(json.dumps(cfg))
    assignment = dict(
        independent_shadow_session=root.name,
        lane_id="LANE_1",
        canonical_instrument_id="instrument",
        venue_native_id="native",
    )
    common = dict(
        authority_effect="NONE",
        paper_execution=False,
        execution_class="ANALYTICAL_SIMULATION_NOT_PAPER_EXECUTION",
    )
    data = {
        "session_manifest.json": dict(
            **common,
            lane_id="LANE_1",
            session_id=root.name,
            n5_assignment=assignment,
            wallclock_session_started=True,
            canonical_instrument_id="instrument",
            venue_instrument_id="native",
        ),
        "terminal_verdict.json": dict(
            **common,
            verdict="ABORT",
            incomplete=True,
            orders_submitted=False,
            credentials_used=False,
            economic_validity_pass=False,
            promotion_pass=False,
        ),
        "shutdown_reason.json": dict(state="ABORTED"),
        "no_order_attestation.json": dict(
            ok=True, orders_allowed=False, orders_submitted=0, broker_writes_performed=0
        ),
        "planned_actual_timestamps.json": dict(
            planned_duration_seconds=7200, started_wall=now - 10
        ),
        "prereg.json": dict(
            fixture_non_authoritative=False,
            no_live=True,
            no_orders=True,
            no_testnet=True,
            evidence_root=str(evidence),
            operator_identity="op",
            approval_identity="owner",
            session_id=root.name,
            expected_repository_sha=run.sha,
            planned_duration_seconds=7200,
        ),
        "repo_sha.txt": run.sha,
    }

    def seal():
        lines = []
        for name, value in data.items():
            raw = (value if isinstance(value, str) else json.dumps(value)).encode()
            (evidence / name).write_bytes(raw)
            lines.append(sha256(raw).hexdigest() + "  " + name)
        manifest = "\n".join(lines).encode()
        (evidence / "evidence_manifest.sha256").write_bytes(manifest)
        return sha256(manifest).hexdigest()

    verdict = SimpleNamespace(
        verified=True,
        result=abort.RESULT_ABORT_VERIFIED,
        verdict="ABORT",
        incomplete=True,
        blockers=[],
    )
    monkeypatch.setattr(abort, "verify_wallclock_evidence_bundle_v1", lambda **kw: verdict)
    monkeypatch.setattr(
        abort.review, "parse_preregistration_contract_v1", lambda raw: SimpleNamespace(**raw)
    )
    monkeypatch.setattr(
        host,
        "read_ranked_run_slot_v1",
        lambda _: SimpleNamespace(independent_shadow_session=root.name),
    )
    monkeypatch.setattr(
        abort.review, "_binding", lambda base, r, i, row, *args: json.loads(row["binding"])
    )
    monkeypatch.setattr(host, "call_starter", lambda *a: pytest.fail("unexpected starter"))
    return SimpleNamespace(
        q=q,
        run=run,
        root=root,
        approval=approval,
        data=data,
        seal=seal,
        digest=seal(),
        verdict=verdict,
        resolve=lambda confirm=None: abort.resolve(q, run, approval, confirm=confirm),
    )


def test_release_only_next_shadow1_and_exclude_both_loops(case):
    q, r = case.q, case.run
    before = q.status()
    assert case.resolve()["state"] == "UNCERTAIN" and q.status() == before
    later = replace(r, id=102)
    q.enqueue(later)
    with pytest.raises(sqlite3.IntegrityError):
        q.change(later, 1, "QUEUED", "PREPARING")
    assert case.resolve(case.digest)["state"] == abort.FINAL
    assert [q.job(r, i) for i in (2, 4, 5)] == before[1:]
    q.change(later, 1, "QUEUED", "PREPARING")
    for slot in (2, 4, 5):
        with pytest.raises(sqlite3.IntegrityError):
            q.change(later, slot, "QUEUED", "PREPARING")
    assert host.drive(q, r, 1, None) == abort.FINAL
    assert case.resolve(case.digest)["state"] == abort.FINAL
    rows, deadline = abort.review._snapshot(journal.Journal(q.root), r)
    row = rows[1]
    assert [e["state"] for e in row["events"]] == [
        "PREPARING",
        "STARTING",
        "UNCERTAIN",
        abort.FINAL,
    ]
    assert row["binding"] == before[0]["binding"]
    status = abort.review._inspect(q.root.parent, r, 1, row, deadline, case.approval, time.time())
    assert a._slot(r, 1, status)[0]["status"] == "NO_CONFIRMED_RETURN"
    assert b._collect(r, 1, row, deadline, time.time()) == dict(
        status="NO_CONFIRMED_RETURN", job_state=abort.FINAL, admitted=False
    )


@pytest.mark.parametrize(
    "file,key,value",
    [
        ("session_manifest.json", "lane_id", "LANE_4"),
        ("session_manifest.json", "session_id", "foreign"),
        ("session_manifest.json", "venue_instrument_id", "foreign"),
        ("terminal_verdict.json", "verdict", "PASS"),
        ("terminal_verdict.json", "incomplete", False),
        ("terminal_verdict.json", "promotion_pass", True),
        ("no_order_attestation.json", "orders_submitted", 1),
        ("shutdown_reason.json", "state", "COMPLETED"),
        ("prereg.json", "expected_repository_sha", "b" * 40),
        ("prereg.json", "no_testnet", False),
        ("planned_actual_timestamps.json", "started_wall", 1),
        ("planned_actual_timestamps.json", "planned_duration_seconds", 3600),
    ],
)
def test_contradiction_even_with_matching_digest(case, file, key, value):
    before = case.q.status()
    case.data[file][key] = value
    with pytest.raises(ValueError):
        case.resolve(case.seal())
    assert case.q.status() == before


@pytest.mark.parametrize(
    "issue", ["lock", "child", "digest", "verifier", "tamper", "conflict", "rollback", "pass"]
)
def test_fail_closed(case, issue):
    q, r = case.q, case.run
    before = q.status()
    if issue in ("child", "lock"):
        path = (
            q.root / "slot-1.lock"
            if issue == "lock"
            else case.root / "Steuerung" / case.root.name / "start.lock"
        )
        with path.open("rb") as fd:
            fcntl.flock(fd, fcntl.LOCK_EX)
            with pytest.raises(BlockingIOError):
                case.resolve(case.digest)
    elif issue == "conflict":
        row = abort.review._snapshot(q, r)[0][1]
        q.change(r, 1, "UNCERTAIN", "RECONCILED")
        with pytest.raises(ValueError, match="CONFLICT"):
            abort._record(q, r, row, case.digest)
        assert q.job(r, 1)["state"] == "RECONCILED"
        return
    else:
        if issue == "verifier":
            case.verdict.verified = False
        if issue == "pass":
            case.verdict.verdict = "PASS"
        if issue == "tamper":
            (abort.shadow_evidence(case.root, 1) / "shutdown_reason.json").write_text("{}")
        if issue == "rollback":
            with q.transaction() as db:
                db.execute(
                    "CREATE TRIGGER stop BEFORE INSERT ON events BEGIN SELECT RAISE(ABORT,'stop'); END"
                )
        with pytest.raises(sqlite3.IntegrityError if issue == "rollback" else ValueError):
            case.resolve("0" * 64 if issue == "digest" else case.digest)
    assert q.status() == before
