"""Each Shadow slot can end its own reservation in the scheduler, never a trade or learning case."""

from dataclasses import replace
import fcntl
import json
from hashlib import sha256
from types import SimpleNamespace
import sqlite3
import time

import pytest

from scripts.ops import admit_scheduled_learning_v1 as a, admit_slot_economics_v1 as b
from scripts.ops.scheduled_test_slots_v1 import (
    host,
    journal,
    shadow1_abort,
    shadow4_abort,
    shadow_abort as abort,
)


@pytest.fixture(params=[1, 4])
def case(tmp_path, monkeypatch, request):
    slot = request.param
    entry = {1: shadow1_abort, 4: shadow4_abort}[slot]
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
    root = q.root / run.session(slot)
    evidence = abort.shadow_evidence(root, slot)
    evidence.mkdir(parents=True)
    locks = [q.root / f"slot-{slot}.lock"]
    if slot == 1:
        locks.append(root / "Steuerung" / root.name / "start.lock")
    for lock in locks:
        lock.parent.mkdir(parents=True, exist_ok=True)
        lock.touch()
    cfg = dict(
        session_id=root.name,
        lane=f"LANE_{slot}",
        surface="SHADOW",
        authority="NONE",
        canonical_instrument_id="instrument",
        native_instrument_id="native",
        n5_source=dict(
            repository_sha=run.sha,
            selection_id="sid",
            transition_id="tid",
            selection_digest="digest",
        ),
    )
    binding = dict(config=cfg, dispatch_at=now - 20)
    for i in journal.SURFACES:
        q.change(run, i, "QUEUED", "PREPARING")
        q.change(run, i, "PREPARING", "STARTING", binding=binding if i == slot else None)
        q.change(run, i, "STARTING", "UNCERTAIN", reason="SLOT_EXIT")
    assignment = dict(
        lane_id=f"LANE_{slot}",
        canonical_instrument_id="instrument",
        venue_native_id="native",
    )
    if slot == 1:
        assignment["independent_shadow_session"] = root.name
        root.with_suffix(".json").write_text(json.dumps(cfg))
        (root / "LANE_1").mkdir()
        (root / "LANE_1/slot.json").write_text(json.dumps(cfg))
    else:
        assignment.update(selection_id="sid", transition_id="tid", selection_digest="digest")
        profile = dict(
            cfg, slot4_position_binding=dict(session_id=root.name, assignment=assignment)
        )
        (root / "slot-gebunden.json").write_text(json.dumps(profile))
        producer = dict(
            module="scripts.ops.run_i17_shadow_learning_companion_v1",
            mode="observe",
            arguments={
                "--ranked-slot-config": str(root / "slot-gebunden.json"),
                "--expected-repository-sha": run.sha,
                "--evidence-root": str(evidence),
            },
        )
        (root / "producer-gebunden.json").write_text(json.dumps(producer))
    common = dict(
        authority_effect="NONE",
        paper_execution=False,
        execution_class="ANALYTICAL_SIMULATION_NOT_PAPER_EXECUTION",
    )
    data = {
        "session_manifest.json": dict(
            **common,
            lane_id=f"LANE_{slot}",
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

    if slot == 4:
        data[abort.CHECKPOINT] = dict(phase="FIRST_MARK", proposed_budget_binding=None)
        monkeypatch.setattr(
            abort,
            "read_slot4_pre_tick_checkpoint_v1",
            lambda root, *args, **kwargs: json.loads((root / abort.CHECKPOINT).read_bytes()),
        )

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
        lambda _: SimpleNamespace(
            independent_shadow_session=root.name, prepared_slot4_session=root.name
        ),
    )
    monkeypatch.setattr(
        abort.review, "_binding", lambda base, r, i, row, *args: json.loads(row["binding"])
    )
    monkeypatch.setattr(host, "call_starter", lambda *a: pytest.fail("unexpected starter"))
    return SimpleNamespace(
        q=q,
        slot=slot,
        entry=entry,
        evidence=evidence,
        run=run,
        root=root,
        approval=approval,
        data=data,
        seal=seal,
        digest=seal(),
        verdict=verdict,
        resolve=lambda confirm=None: entry.resolve(q, run, approval, confirm=confirm),
    )


def test_release_only_next_shadow_and_exclude_both_loops(case):
    q, r, slot = case.q, case.run, case.slot
    before = q.status()
    assert case.resolve()["state"] == "UNCERTAIN" and q.status() == before
    later = replace(r, id=102)
    q.enqueue(later)
    with pytest.raises(sqlite3.IntegrityError):
        q.change(later, slot, "QUEUED", "PREPARING")
    assert case.resolve(case.digest)["state"] == case.entry.FINAL
    assert all(q.job(r, job["slot"]) == job for job in before if job["slot"] != slot)
    q.change(later, slot, "QUEUED", "PREPARING")
    for other in set(journal.SURFACES) - {slot}:
        with pytest.raises(sqlite3.IntegrityError):
            q.change(later, other, "QUEUED", "PREPARING")
    assert host.drive(q, r, slot, None) == case.entry.FINAL
    assert case.resolve(case.digest)["state"] == case.entry.FINAL
    rows, deadline = abort.review._snapshot(journal.Journal(q.root), r)
    row = rows[slot]
    assert [e["state"] for e in row["events"]] == [
        "PREPARING",
        "STARTING",
        "UNCERTAIN",
        case.entry.FINAL,
    ]
    assert row["binding"] == next(j["binding"] for j in before if j["slot"] == slot)
    status = abort.review._inspect(
        q.root.parent, r, slot, row, deadline, case.approval, time.time()
    )
    assert a._slot(r, slot, status)[0]["status"] == "NO_CONFIRMED_RETURN"
    assert b._collect(r, slot, row, deadline, time.time()) == dict(
        status="NO_CONFIRMED_RETURN", job_state=case.entry.FINAL, admitted=False
    )


@pytest.mark.parametrize(
    "file,key,value",
    [
        ("session_manifest.json", "lane_id", "LANE_3"),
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
    q, r, slot = case.q, case.run, case.slot
    before = q.status()
    if issue == "child" and slot == 4:
        (case.evidence / "session.lock").touch()
        with pytest.raises(ValueError, match="RESTART_OR_ACTIVE"):
            case.resolve(case.digest)
    elif issue in ("child", "lock"):
        path = (
            q.root / f"slot-{slot}.lock"
            if issue == "lock"
            else case.root / "Steuerung" / case.root.name / "start.lock"
        )
        with path.open("rb") as fd:
            fcntl.flock(fd, fcntl.LOCK_EX)
            with pytest.raises(BlockingIOError):
                case.resolve(case.digest)
    elif issue == "conflict":
        row = abort.review._snapshot(q, r)[0][slot]
        q.change(r, slot, "UNCERTAIN", "RECONCILED")
        with pytest.raises(ValueError, match="CONFLICT"):
            abort._record(q, r, row, case.digest, slot)
        assert q.job(r, slot)["state"] == "RECONCILED"
        return
    else:
        if issue == "verifier":
            case.verdict.verified = False
        if issue == "pass":
            case.verdict.verdict = "PASS"
        if issue == "tamper":
            (case.evidence / "shutdown_reason.json").write_text("{}")
        if issue == "rollback":
            with q.transaction() as db:
                db.execute(
                    "CREATE TRIGGER stop BEFORE INSERT ON events BEGIN SELECT RAISE(ABORT,'stop'); END"
                )
        with pytest.raises(sqlite3.IntegrityError if issue == "rollback" else ValueError):
            case.resolve("0" * 64 if issue == "digest" else case.digest)
    assert q.status() == before


@pytest.mark.parametrize("slot", [2, 3, 5, True])
def test_no_other_surface(slot):
    with pytest.raises(ValueError, match="SHADOW_ABORT_SCOPE"):
        abort.resolve(None, None, None, slot=slot)


@pytest.mark.parametrize("case", [4], indirect=True)
@pytest.mark.parametrize(
    "issue",
    [
        "successor",
        "symlink",
        "preparation",
        "restart_lock",
        "handoff",
        "origin",
        "producer",
        "selection",
        "assignment",
        "foreign",
    ],
)
def test_four_requires_the_original(case, issue):
    before = case.q.status()
    if issue == "successor":
        (case.root / "successor").mkdir()
    elif issue == "symlink":
        (case.root / "successor").symlink_to(case.root / "missing")
    elif issue == "restart_lock":
        case.evidence.with_name("evidence.shadow-restart.lock").touch()
    elif issue == "producer":
        path = case.root / "producer-gebunden.json"
        producer = json.loads(path.read_bytes())
        producer["arguments"]["--restart-authorization"] = "foreign"
        path.write_text(json.dumps(producer))
    elif issue in ("selection", "assignment", "foreign"):
        assignment = case.data["session_manifest.json"]["n5_assignment"]
        if issue == "foreign":
            assignment["independent_shadow_session"] = case.root.name
        else:
            assignment["selection_digest"] = "wrong"
        if issue != "assignment":
            path = case.root / "slot-gebunden.json"
            profile = json.loads(path.read_bytes())
            profile["slot4_position_binding"]["assignment"] = assignment
            path.write_text(json.dumps(profile))
    else:
        (
            case.evidence
            / {
                "preparation": "ranked_shadow_restart_preparation_v1.json",
                "handoff": "shadow_restart_successor.json",
                "origin": "slot4_restart_origin.json",
            }[issue]
        ).touch()
    with pytest.raises(ValueError, match="SHADOW4"):
        case.resolve(case.seal())
    assert before == case.q.status()


@pytest.mark.parametrize("case", [4], indirect=True)
@pytest.mark.parametrize("issue", ["pending", "proposed", "missing", "late_successor"])
def test_four_requires_completed_checkpoint_and_no_concurrent_restart(case, issue, monkeypatch):
    before = case.q.status()
    if issue == "missing":
        del case.data[abort.CHECKPOINT]
    elif issue == "pending":
        case.data[abort.CHECKPOINT]["phase"] = "CHANGE_PENDING"
    elif issue == "proposed":
        case.data[abort.CHECKPOINT]["proposed_budget_binding"] = {"unresolved": True}
    else:
        write = abort._record

        def race(*args):
            (case.root / "successor").mkdir()
            return write(*args)

        monkeypatch.setattr(abort, "_record", race)
    with pytest.raises(ValueError, match="SHADOW4"):
        case.resolve(case.seal())
    assert before == case.q.status()
