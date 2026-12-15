"""Shadow 1 rejected before observation. Only temporary files, no market contact."""

from dataclasses import replace
from datetime import datetime, timezone
import fcntl
from hashlib import sha256
import json
import sqlite3
import time
from types import SimpleNamespace

import pytest

from scripts.ops import admit_scheduled_learning_v1 as a, admit_slot_economics_v1 as b
from scripts.ops.scheduled_test_slots_v1 import host, journal, shadow1_prestart as recovery
from scripts.ops.shadow_slot1_single_run_v1 import controller


def write(path, data):
    path.write_text(json.dumps(data))


def utc(at):
    return datetime.fromtimestamp(at, timezone.utc).isoformat()


@pytest.fixture
def case(tmp_path, monkeypatch):
    q = journal.Journal(tmp_path.resolve() / "receiver")
    now = int(time.time()) - 1
    run = journal.Run(107, recovery.REFERENCE, now - 305, 1)
    clock = SimpleNamespace(time=lambda: now - 400)
    monkeypatch.setattr(journal, "time", clock)
    q.initialize(3600)
    clock.time = lambda: now - 300
    q.enqueue(run)
    root = q.root / run.session(1)
    session = root.name
    native = "BTC-USDT-SWAP"
    cfg = dict(
        session_id=session,
        lane="LANE_1",
        surface="SHADOW",
        authority="NONE",
        canonical_instrument_id="canonical",
        native_instrument_id=native,
        n5_source={"repository_sha": run.sha},
        assignment_policy="original",
    )
    binding = dict(config=cfg, profile_digest=None, dispatch_at=now - 300)
    for i in journal.SURFACES:
        q.change(run, i, "QUEUED", "PREPARING")
        q.change(run, i, "PREPARING", "STARTING", binding=binding)
    clock.time = lambda: now
    for i in journal.SURFACES:
        q.change(run, i, "STARTING", "UNCERTAIN", reason=f"SLOT_{i}_EXIT_1")
    monkeypatch.setattr(host, "call_starter", lambda *args: pytest.fail("unexpected start"))
    # Stand in for the prior dispatch and the N5 publications only.
    monkeypatch.setattr(recovery.review, "_binding", lambda *args: binding)
    original = SimpleNamespace(
        independent_shadow_session=session,
        global_assignment=True,
        lane_id="LANE_1",
        reference=lambda: {"selection_digest": "first"},
        selection=SimpleNamespace(venue_native_id=native, to_dict=lambda: {}),
    )
    monkeypatch.setattr(controller, "read_ranked_run_slot_v1", lambda cfg: original)
    monkeypatch.setattr(
        controller.runner,
        "inspect_code_provenance_v1",
        lambda repo: SimpleNamespace(working_tree_status="CLEAN", git_sha=run.sha),
    )
    write(root.with_suffix(".json"), cfg)
    controller.prepare_folder(root, root.with_suffix(".json"), session)
    monkeypatch.setattr(recovery.selection, "seed_reference", lambda *args: original.reference())
    control = root / "Steuerung" / session
    control.mkdir(parents=True)
    locks = [q.root / "slot-1.lock", root / "vorbereitung.lock", control / "start.lock"]
    for path in locks:
        path.touch()
    abort = control / ("abbruch-" + "c" * 32 + ".json")
    write(abort, dict(grund=recovery.REJECTION, sitzung=session, typ="FundingOutsideWindow"))
    market = root / ("Markt-" + "a" * 32)
    market.mkdir()
    for name in (
        "slot1-cap21",
        "slot1-ranking",
        "slot1-global-ranking",
        "cap21-1",
        "cap21-2",
        "topology/durable_lane_assignment_v1",
        "topology/LANE_1",
    ):
        (market / name).mkdir(parents=True)
    for name in (
        "slot1-publication.lock",
        "universe-acquisition-1.json",
        "universe-acquisition-2.json",
        "economic-md-bundles.json.gz",
        "public-get-receipts.jsonl.gz",
    ):
        (market / name).touch()
    write(
        market / "market-capture.json",
        dict(
            revision=run.sha,
            started_at_utc=utc(now - 280),
            completed_at_utc=utc(now - 4),
            final_observed_unix=now - 5,
            source="PUBLIC_OKX_EEA_FUTURES_AND_SWAP",
            orders_sent=0,
            permits_created=0,
            private_gets=0,
            missing_collections=[],
            final_cap21_round=2,
        ),
    )
    attempt = root / ("Vorstart-" + "a" * 32)
    facts = attempt / "public-facts"
    facts.mkdir(parents=True)
    updated = dict(cfg, n5_source={"selection_digest": "second"})
    write(attempt / "slot.json", updated)
    inst = SimpleNamespace(
        venue_native_inst_id=native,
        instrument_type="SWAP",
        canonical_instrument_id="canonical",
        base_currency="BTC",
        quote_currency="USDT",
    )
    current = SimpleNamespace(
        global_assignment=True,
        lane_id="LANE_1",
        independent_shadow_session=session,
        prepared_slot4_session=None,
        instrument=inst,
        selection_root=market / "topology/LANE_1",
        reference=lambda: updated["n5_source"],
        require_current_v1=lambda t: None,
        selection=SimpleNamespace(
            venue_native_id=native,
            valid_until=utc(now + 7400),
            selected_at_wall_time=utc(now - 3),
            integrity_digest="second",
        ),
    )
    monkeypatch.setattr(recovery, "current_global_run_config_v1", lambda *args, **kw: updated)
    monkeypatch.setattr(
        recovery, "read_ranked_run_slot_v1", lambda c: current if c == updated else original
    )
    report = market / "zulassungspruefung.json"
    write(
        report,
        dict(
            repository_sha=run.sha,
            scope="PREPARED_NONLIVE_TEST_COHORT",
            observation_seconds=7200,
            instrument_valid_until=current.selection.valid_until,
            prepared_instruments={"LANE_1": {"original": original.reference()}},
            paper_slots=[],
            cap21_root=str(market / "slot1-cap21"),
            cap22_root=str(market / "slot1-ranking"),
            global_ranking_root=str(market / "slot1-global-ranking"),
            shadow_slots=[
                dict(
                    status="CAP23_ACTIVE",
                    session=session,
                    slot_config=updated,
                    zuweisung=current.reference(),
                    selection_root=str(current.selection_root),
                    selection_digest="second",
                )
            ],
        ),
    )
    body = facts / "funding.json"
    receipts = facts / "receipts.json"

    def capture(age_ms=180001, *, fields=None, **kwargs):
        item = dict(
            instId=native,
            instType="SWAP",
            method="current_period",
            ts=str((now - 1) * 1000 - age_ms),
            fundingTime=str((now + 3600) * 1000),
            fundingRate="0",
            minFundingRate="-0.01",
            maxFundingRate="0.01",
        )
        write(body, dict(code="0", data=[dict(item, **(fields or {}))]))
        meta = dict(
            file=str(body),
            acquired_at_utc=utc(now - 1),
            body_sha256=sha256(body.read_bytes()).hexdigest(),
            data_safety_source_kind="real",
            endpoint=f"/api/v5/public/funding-rate?instId={native}",
            method="GET",
            http_status=200,
            error_class="",
            historical_reuse=False,
            get_performed=True,
            auth_header_sent=False,
            venue_live_contact=True,
            pretrade_decision_id=session + ":funding",
            transport_class="FULL_CORE_PRODUCTIVE_READ_ONLY_GET_V1",
        )
        write(receipts, {"funding": dict(meta, **kwargs)})

    capture()
    return SimpleNamespace(
        q=q,
        run=run,
        root=root,
        control=control,
        locks=locks,
        attempt=attempt,
        market=market,
        abort=abort,
        body=body,
        report=report,
        receipts=receipts,
        capture=capture,
        now=now,
        resolve=lambda proof=None: recovery.resolve(q, run, None, confirm=proof),
    )


def test_only_next_job_can_take_one_without_admission(case):
    q, run = case.q, case.run
    before = q.status()
    preview = case.resolve()
    assert preview["state"] == "UNCERTAIN" and q.status() == before
    later = replace(run, id=108)
    q.enqueue(later)
    with pytest.raises(sqlite3.IntegrityError):
        q.change(later, 1, "QUEUED", "PREPARING")
    for _ in range(2):
        result = case.resolve(preview["proof_sha256"])
        assert result == dict(preview, state=recovery.FINAL)
    assert case.resolve() == result and result["authority"] == "NONE"
    assert host.drive(q, run, 1, None) == recovery.FINAL
    q.change(later, 1, "QUEUED", "PREPARING")
    for slot in (2, 4, 5):
        assert q.job(run, slot) == next(x for x in before if x["slot"] == slot)
        with pytest.raises(sqlite3.IntegrityError):
            q.change(later, slot, "QUEUED", "PREPARING")
    rows, deadline = recovery.review._snapshot(q, run)
    row = rows[1]
    assert [x["state"] for x in row["events"]] == [
        "PREPARING",
        "STARTING",
        "UNCERTAIN",
        recovery.FINAL,
    ]
    assert row["events"][-2]["reason"] == "SLOT_1_EXIT_1"
    assert row["reason"] == recovery.PREFIX + preview["proof_sha256"]
    assert row["binding"] == before[0]["binding"]
    status = recovery.review._inspect(q.root.parent, run, 1, row, deadline, None, time.time())
    assert a._slot(run, 1, status)[0]["status"] == "NO_CONFIRMED_RETURN"
    assert b._collect(run, 1, row, deadline, time.time())["admitted"] is False


@pytest.mark.parametrize("index", [0, 1, 2])
def test_busy(case, index):
    proof = case.resolve()["proof_sha256"]
    with case.locks[index].open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(BlockingIOError):
            case.resolve(proof)
    assert case.q.job(case.run, 1)["state"] == "UNCERTAIN"


@pytest.mark.parametrize("age", [180000, 179999, 0, -1])
def test_must_already_be_stale_at_receipt(case, age):
    case.capture(age)
    with pytest.raises(ValueError, match="STALE_FUNDING_UNPROVEN"):
        case.resolve()


@pytest.mark.parametrize(
    "override",
    [
        {"pretrade_decision_id": "other:funding"},
        {"endpoint": "/wrong"},
        {"auth_header_sent": True},
        {"historical_reuse": True},
        {"transport_class": "WS"},
        {"data_safety_source_kind": "synthetic"},
        {"http_status": 403},
        {"file": "other"},
        {"get_performed": False},
        {"venue_live_contact": False},
        {"acquired_at_utc": "2020-01-01T00:00:00Z"},
        {"body_sha256": "a" * 64},
    ],
)
def test_unbound_get(case, override):
    case.capture(**override)
    with pytest.raises(ValueError):
        case.resolve()


@pytest.mark.parametrize(
    "problem",
    [
        "session",
        "stop",
        "second_attempt",
        "second_abort",
        "wrong_session",
        "wrong_error",
        "extra_get",
        "budget",
        "binding",
        "foreign_slot",
        "seed",
        "report",
        "hardlink",
        "symlink",
        "duplicate",
        "resumed",
        "tamper",
        "prepared",
        "producer",
        "missing",
        "new_proof",
        "bad_confirm",
    ],
)
def test_no_release_on_conflict(case, problem):
    proof = case.resolve()["proof_sha256"]
    if problem == "session":
        (case.root / "Zustand").mkdir()
    elif problem == "stop":
        (case.control / "STOP").touch()
    elif problem == "second_attempt":
        (case.root / ("Vorstart-" + "b" * 32)).mkdir()
    elif problem == "second_abort":
        (case.control / ("abbruch-" + "d" * 32 + ".json")).touch()
    elif problem in ("wrong_error", "wrong_session"):
        data = json.loads(case.abort.read_bytes())
        data["typ" if problem == "wrong_error" else "sitzung"] = "other"
        write(case.abort, data)
    elif problem == "extra_get":
        (case.body.parent / "book.json").touch()
    elif problem == "budget":
        (case.body.parent / "minimum-lot.json").touch()
    elif problem == "binding":
        (case.market / "Shadowbindung").mkdir()
    elif problem == "foreign_slot":
        write(case.attempt / "slot.json", {"lane": "LANE_4"})
    elif problem == "seed":
        write(case.root.with_suffix(".json"), {})
    elif problem == "report":
        report = json.loads(case.report.read_bytes())
        report["shadow_slots"][0]["selection_digest"] = "wrong"
        write(case.report, report)
    elif problem == "hardlink":
        (case.root.parent / "other").hardlink_to(case.body)
    elif problem == "symlink":
        target = case.body.rename(case.root.parent / "other")
        case.body.symlink_to(target)
    elif problem == "duplicate":
        case.abort.write_text('{"typ":"other",' + case.abort.read_text()[1:])
    elif problem == "resumed":
        case.q.change(case.run, 1, "UNCERTAIN", "STARTING")
        case.q.change(case.run, 1, "STARTING", "UNCERTAIN", reason="SLOT_1_EXIT_1")
    elif problem == "tamper":
        case.body.write_bytes(case.body.read_bytes() + b" ")
    elif problem == "prepared":
        (case.attempt / "vorbereitung.json").touch()
    elif problem == "producer":
        file = case.root / "LANE_1/vorbereitung.json"
        data = json.loads(file.read_bytes())
        data["producer"]["arguments"]["--operator-go"] = "elsewhere"
        write(file, data)
    elif problem == "missing":
        case.receipts.unlink()
    elif problem == "new_proof":
        case.capture(200000)
    else:
        proof = "0" * 64
    before = case.q.status()
    with pytest.raises(ValueError):
        case.resolve(proof)
    assert case.q.status() == before


def test_source_pin(case):
    with pytest.raises(ValueError, match="UNREVIEWED_START_PATH"):
        recovery.resolve(case.q, replace(case.run, sha="1" * 40), None)


def test_wrong_confirmed_history(case):
    proof = case.resolve()["proof_sha256"]
    case.resolve(proof)
    case.capture(210000)
    with pytest.raises(ValueError, match="HISTORY_CHANGED"):
        case.resolve()


def test_job_changed_before_transaction(case):
    rows, _ = recovery.review._snapshot(case.q, case.run)
    files = recovery._inventory(case.root)
    case.q.change(case.run, 1, "UNCERTAIN", "STARTING")
    with pytest.raises(ValueError, match="JOB_CONFLICT"):
        recovery._record(case.q, case.run, rows[1], case.root, files, "0" * 64)
    assert case.q.job(case.run, 1)["state"] == "STARTING"


def test_rollback_on_new_session_before_commit(case, monkeypatch):
    proof = case.resolve()["proof_sha256"]
    read = recovery._inventory
    count = 0

    def race(root):
        nonlocal count
        count += 1
        if count == 4:
            (root / "Zustand").mkdir()
        return read(root)

    monkeypatch.setattr(recovery, "_inventory", race)
    before = recovery.review._snapshot(case.q, case.run)
    with pytest.raises(ValueError, match="SESSION_PRESENT"):
        case.resolve(proof)
    assert recovery.review._snapshot(case.q, case.run) == before


@pytest.mark.parametrize(
    "fields",
    [
        {"instId": "other"},
        {"instType": "FUTURES"},
        {"method": "other"},
        {"ts": "1234567890"},
        {"fundingTime": "1000000000000"},
    ],
)
def test_wrong_or_ambiguous_funding_event(case, fields):
    case.capture(fields=fields)
    with pytest.raises(ValueError):
        case.resolve()


def test_replay_needs_the_actual_rejection(case, monkeypatch):
    monkeypatch.setattr(recovery, "terms", lambda *args: ())
    with pytest.raises(ValueError, match="REJECTION_NOT_REPRODUCED"):
        case.resolve()


def test_stale_local_receipt_is_inconclusive(case):
    instrument = SimpleNamespace(
        instrument_type="SWAP",
        base_currency="BTC",
        quote_currency="USDT",
        venue_native_inst_id="BTC-USDT-SWAP",
    )
    with pytest.raises(ValueError, match="CAPTURE_OUTSIDE_OBSERVATION"):
        recovery._funding(case.body.parent, case.root.name, instrument, case.now - 2, case.now + 15)


def test_lost_lock(case, monkeypatch):
    old = recovery._funding

    def changed(*args):
        data = old(*args)
        case.locks[0].rename(case.root.parent / "previous.lock")
        case.locks[0].touch()
        return data

    proof = case.resolve()["proof_sha256"]
    monkeypatch.setattr(recovery, "_funding", changed)
    with pytest.raises(ValueError, match="LOCK_CHANGED"):
        case.resolve(proof)
    assert case.q.job(case.run, 1)["state"] == "UNCERTAIN"
