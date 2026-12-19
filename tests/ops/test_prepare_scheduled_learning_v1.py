"""Read-only rehearsal. The actual decision/bundle and Paper owners have separate suites."""

from dataclasses import replace
from datetime import datetime, timezone
from types import SimpleNamespace
import hashlib
import json
import sqlite3

import pytest

from scripts.ops import prepare_scheduled_learning_v1 as review
from scripts.ops.scheduled_test_slots_v1 import host, journal
from tests.ops import test_scheduled_test_slots_v1 as starters
from tests.ops.test_scheduled_test_slots_v1 import env as env, approved as approved

pytestmark = pytest.mark.usefixtures("n1_path_reservation")
REV = starters.REV
NOW = starters.NOW
GO = host.LocalApproval("local", "approved")


def save(path, data):
    path.write_text(json.dumps(data))


def hashes(folder):
    return {
        f.relative_to(folder): hashlib.sha256(f.read_bytes()).hexdigest()
        for f in folder.rglob("*")
        if f.is_file()
    }


@pytest.fixture
def series(env, approved, monkeypatch, request):
    # Use the actual N5 producer and receiver journal, with isolated local input roots.
    j = journal.Journal(env.folder / "receiver")
    env.clock.now = NOW - 1
    j.initialize(3600)
    env.clock.now = NOW + 1
    env.j = j
    mode = getattr(request, "param", "schedule")
    manual = mode == "manual"
    if manual:
        from tests.ops.test_manual_test_slots_v1 import configure, issue

        env.clock.now = NOW
        configure(env, monkeypatch)
        env.run = starters.cli.checked_run(issue(start=True)["run_id"], REV)
        env.clock.now = NOW + 1
    inputs = env.folder / "inputs" / str(env.run.id)
    inputs.mkdir(parents=True)
    capture = inputs / ("capture-" + "a" * 32)
    capture.mkdir()
    # Publish in the final directory. The topology contains absolute paths.
    rows = [
        starters.fixtures._perp(base + "-USDT-SWAP", base=base, ct_val="10")
        for base in ("ETH", "SOL", "ADA", "BTC", "AKE")
    ]
    chain = starters.fixtures._build_chain(capture, rows)
    chain["universe_root"].rename(capture / "cap21-2")
    rank = starters.load_and_validate_ranking_snapshot_v1(
        chain["ranking_root"], expected_repository_sha=REV
    ).snapshot
    topo = capture / "topology"
    writer = starters.DurableLaneAssignmentSingleWriterV1(starters.checkpoint_root_for(topo))
    writer.acquire()
    try:
        pub = starters.publication.publish_checked_lane_selections_v1(
            membership=starters._membership(
                rank.to_dict(), [c.canonical_instrument_id for c in rank.ranked_candidates]
            ),
            ranking_snapshot=rank.to_dict(),
            topology_state_root_base=topo,
            writer=writer,
            repository_sha=REV,
            producer_observed_at_unix=NOW,
            selection_validity_seconds=starters.selection_horizon(rank.event_time, NOW),
        )
    finally:
        writer.release()
    save(
        inputs / "generation.json",
        dict(
            identity=env.run.identity(),
            folder=capture.name,
            round=2,
            ranking=rank.integrity_digest,
            selections={k: v.integrity_digest for k, v in pub.selections.items() if k != "LANE_3"},
        ),
    )
    save(
        capture / "market-capture.json",
        dict(
            revision=REV,
            source="PUBLIC_OKX_EEA_FUTURES_AND_SWAP",
            final_cap21_round=2,
            started_at_utc=datetime.fromtimestamp(NOW, timezone.utc)
            .isoformat()
            .replace("+00:00", "Z"),
            final_observed_unix=NOW,
            missing_collections=[],
            orders_sent=0,
            permits_created=0,
            private_gets=0,
        ),
    )
    local = replace(
        approved,
        topology_root=topo,
        ranking_root=capture / "ranking",
        universe_root=capture / "cap21-2",
    )
    starters.fake_starters(env, monkeypatch)
    if manual:

        def schedule(queue, run, unused):
            assert unused is None and run == env.run
            return host.dispatch(queue, run, local)

        args = dict(workers=SimpleNamespace(schedule=schedule))
        assert starters.cli.poll(j, REV, **args)[env.run.id] == dict.fromkeys(
            journal.SURFACES, "RETURNED"
        )
        assert starters.cli.poll(j, REV, **args) == {}
    else:
        expected = dict.fromkeys(journal.SURFACES, "RETURNED")
        if mode == "five":
            env.data["display_title"] = journal.FIVE_SLOT_TITLE
            expected[3] = "QUEUED"
        assert starters.cli.poll(j, REV, local)[env.run.id] == expected
    for slot in journal.SURFACES:
        root = j.root / env.run.session(slot)
        if slot in (2, 5):
            p = root / "paper-profile.json"
            save(
                p,
                dict(
                    review._read(p),
                    repository_sha=REV,
                    authority="NONE",
                    duration_seconds=7200,
                    execution_environment="INTERNAL_SIMULATED_EXECUTION",
                    venue_order_transport=False,
                ),
            )
        else:
            state = root / "Zustand" / root.name if slot == 1 else root
            e = state / "sources" / "shadow" / root.name / "evidence"
            if slot == 4:
                cfg = json.loads(j.job(env.run, slot)["binding"])["config"]
                assignment = review.read_ranked_run_slot_v1(cfg)
                cfg["shadow_entry_admission"] = dict(
                    occupancy=assignment.reference(),
                    selection_digest=assignment.selection.integrity_digest,
                    selection_root=str(assignment.selection_root),
                    ranking_root=str(local.ranking_root),
                    universe_root=str(local.universe_root),
                )
                cfg["slot4_position_binding"] = dict(
                    session_id=root.name, assignment=assignment.reference()
                )
                save(root / "slot-gebunden.json", cfg)
            p = e / "session_manifest.json"
            manifest = review._read(p)
            if slot == 1:
                manifest["n5_assignment"]["selection_digest"] = "renewed-at-start"
            save(
                p,
                dict(
                    manifest,
                    mark_price_field="markPx",
                    book_receive_clock="unix_seconds",
                    paper_execution=False,
                ),
            )
            save(
                e / "planned_actual_timestamps.json",
                dict(started_wall=NOW + 1, planned_duration_seconds=7200),
            )
            save(
                e / "config_snapshot.json",
                dict(schema="productive_wallclock_runtime_v1", use_real_network=True),
            )
            save(
                e / "prereg.json",
                dict(
                    session_id=root.name,
                    expected_repository_sha=REV,
                    planned_duration_seconds=7200,
                    fixture_non_authoritative=False,
                    no_live=True,
                    no_orders=True,
                    no_testnet=True,
                    operator_identity=GO.operator,
                    approval_identity=GO.approval,
                ),
            )
            (e / "evidence_manifest.sha256").write_text("manifest")
    monkeypatch.setattr(
        review, "parse_preregistration_contract_v1", lambda raw: SimpleNamespace(**raw)
    )
    monkeypatch.setattr(
        review,
        "read_recorded_paper_slot_v1",
        lambda p: SimpleNamespace(lane_id=p["binding"]["lane_id"], quote_currency="USDT"),
    )
    env.decision = "2023-11-14T23:00:00.000000001Z"

    def verify(*, evidence_root, select_first_typed_shadow_decision):
        assert select_first_typed_shadow_decision
        m = review._read(evidence_root / "session_manifest.json")
        d = dict(
            m,
            repository_sha=REV,
            decision_event_time_utc=env.decision,
            decision_event_ref="d",
            mark_event_ts_unix=NOW + 1,
            mark_receive_ts_unix=NOW + 1.1,
            decision_input_available_ts_unix=NOW + 1.2,
            decision_semantic_digest="decision",
            decision_input_digest="input",
            mapping_digest="mapping",
            shadow_manifest_sha256=hashlib.sha256(b"manifest").hexdigest(),
        )
        return SimpleNamespace(
            verified=True,
            incomplete=False,
            verdict="PASS",
            typed_ddo_requirement_met=True,
            selected_shadow_decision=d,
        )

    monkeypatch.setattr(review, "verify_wallclock_evidence_bundle_v1", verify)
    monkeypatch.setattr(review, "time", SimpleNamespace(time=lambda: env.clock.now))
    env.clock.now = NOW + 7202
    with sqlite3.connect(j.db) as db:
        db.execute("UPDATE events SET at=? WHERE state='RETURNED'", (env.clock.now,))
        db.execute("UPDATE jobs SET updated=? WHERE state='RETURNED'", (env.clock.now,))
    return env


def report(s):
    return review.prepare(s.folder, REV, GO, s.run)["slots"]


@pytest.mark.parametrize("precision", [12, 28, 60])
def test_shadow_decision_window_preserves_nanoseconds(series, precision):
    import decimal

    def snapshot():
        with decimal.localcontext() as caller:
            caller.prec = precision
            caller.traps[decimal.Inexact] = True
            return report(series)

    def event(seconds, nanos):
        whole = datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
        return f"{whole}.{nanos:09d}Z"

    start = NOW + 1
    end = start + journal.DURATION
    for at in (event(start, 0), event(end, 0)):
        series.decision = at
        rows = snapshot()
        for slot in ("1", "4"):
            assert rows[slot]["decision_at"] == series.decision
            assert rows[slot]["status"] == "O4_PENDING"
    for at in (event(start - 1, 999999999), event(end, 1)):
        series.decision = at
        rows = snapshot()
        for slot in ("1", "4"):
            assert rows[slot]["status"] == "SOURCE_REVIEW_BLOCKED"
            assert rows[slot]["reason"] == "SHADOW_WINDOW_MISMATCH"


def test_isolated_series_and_idempotent_readback(series):
    before = hashes(series.folder)
    assert review.prepare(series.folder, REV, GO)["available_run_ids"] == [series.run.id]
    slots = report(series)
    assert slots == report(series)
    assert {k: r["status"] for k, r in slots.items()} == {
        "1": "O4_PENDING",
        "2": "NO_FILL",
        "4": "O4_PENDING",
        "5": "NO_FILL",
    }, slots
    assert len({r["instrument"] for r in slots.values()}) == 4
    assert slots["1"]["review_key"] != slots["4"]["review_key"]
    assert slots["1"]["observed_selection"] != slots["1"]["initial_selection"]
    assert all(
        r["admitted"] is False and r["policy"] == review.TEST_SOURCE_EXCLUDED
        for r in slots.values()
    )
    assert hashes(series.folder) == before


@pytest.mark.parametrize(
    "at,start",
    [
        ("2023-11-14T23:00:00Z", "2023-11-14T23:00:00Z"),
        ("2023-11-14T23:00:00.000000001Z", "2023-11-15T00:00:00Z"),
        ("2023-11-14T23:59:59.999Z", "2023-11-15T00:00:00Z"),
    ],
)
def test_o4_due_never_means_known(series, at, start):
    series.decision = at
    shadow = report(series)["4"]
    assert shadow["measurement_start"] == start
    assert shadow["status"] == "O4_PENDING"
    series.clock.now = datetime.fromisoformat(
        shadow["measurement_end"].replace("Z", "+00:00")
    ).timestamp()
    due = report(series)["4"]
    assert due["review_key"] == shadow["review_key"]
    assert due["status"] == "O4_DUE_UNVERIFIED" and due["known_at"] is None and not due["admitted"]


@pytest.mark.parametrize(
    "change",
    [
        "SLOT",
        "FOREIGN",
        "EVENT",
        "MANIFEST",
        "FIXTURE",
        "N5",
        "WINDOW",
        "MISSING",
        "PAPER",
        "CAPTURE",
    ],
)
def test_corrupt_source_stays_out(series, change):
    s = series
    root = s.j.root / s.run.session(4)
    evidence = root / "sources" / "shadow" / root.name / "evidence"
    if change in ("SLOT", "FOREIGN", "EVENT"):
        with sqlite3.connect(s.j.db) as db:
            if change == "SLOT":
                db.execute("UPDATE jobs SET surface='TESTNET' WHERE slot=4")
            if change == "FOREIGN":
                db.execute("UPDATE runs SET source='legacy'")
            if change == "EVENT":
                db.execute("DELETE FROM events WHERE slot=4")
        if change != "EVENT":
            with pytest.raises(ValueError, match="JOB_BINDING_CHANGED"):
                report(s)
            return
    if change == "MANIFEST":
        (evidence / "evidence_manifest.sha256").write_text("changed")
    if change == "FIXTURE":
        p = evidence / "prereg.json"
        save(p, dict(review._read(p), fixture_non_authoritative=True))
    if change == "WINDOW":
        p = evidence / "planned_actual_timestamps.json"
        save(p, dict(review._read(p), planned_duration_seconds=3600))
    if change == "MISSING":
        (evidence / "session_manifest.json").unlink()
    if change == "PAPER":
        p = s.j.root / s.run.session(5) / "paper-profile.json"
        p.write_bytes((s.j.root / s.run.session(2) / "paper-profile.json").read_bytes())
    if change in ("N5", "CAPTURE"):
        p = s.folder / "inputs" / str(s.run.id) / "generation.json"
        d = review._read(p)
        if change == "N5":
            d["selections"]["LANE_4"] = d["selections"]["LANE_1"]
            save(p, d)
        else:
            q = p.parent / d["folder"] / "market-capture.json"
            save(q, dict(review._read(q), orders_sent=1))
    slots = report(s)
    assert slots["5" if change == "PAPER" else "4"]["status"] == "SOURCE_REVIEW_BLOCKED"
    if change != "CAPTURE":
        assert slots["2"]["status"] == "NO_FILL"


def test_repeated_delivery_wrong_approval_and_revision(series):
    s = series
    assert review.prepare(s.folder, REV, GO, replace(s.run, attempt=2))["slots"] == report(s)
    with pytest.raises(ValueError, match="WRONG_SERIES_REVISION"):
        review.prepare(s.folder, "b" * 40, GO, s.run)
    other = review.prepare(s.folder, REV, host.LocalApproval("other", "other"), s.run)
    assert all(e.get("reason") == "SLOT_OR_APPROVAL_MISMATCH" for e in other["slots"].values())


def test_no_run_does_not_open_an_archive_or_dispatch(env):
    j = journal.Journal(env.folder / "receiver")
    j.initialize(3600)
    (env.folder / "legacy-paper").mkdir()
    before = hashes(env.folder)
    data = review.prepare(env.folder, REV, GO)
    assert data["available_run_ids"] == []
    assert {e["status"] for e in data["slots"].values()} == {"NO_NEW_RUN"}
    assert hashes(env.folder) == before
    with pytest.raises(ValueError, match="JOB_BINDING_CHANGED"):
        review.prepare(env.folder, REV, GO, env.run)


@pytest.mark.parametrize("slot", [2, 5])
@pytest.mark.parametrize(
    "change",
    [
        "ok",
        "swap",
        "missing_fee",
        "slippage_twice",
        "wrong_unit",
        "no_decision",
        "duplicate",
        "open",
        "blocked",
    ],
)
def test_only_verified_closed_episodes_without_a_second_slippage_deduction(
    series, monkeypatch, slot, change
):
    s = series
    root = s.j.root / s.run.session(slot)
    cfg = review._read(root / "paper-profile.json")["ranked_config"]
    save(
        root / "closeout.json",
        dict(last_booking=None if change == "open" else dict(status="NET_REVERSAL_BOOKED")),
    )

    save(root / "opening-fill.json", dict(fill_id="OPEN"))

    def fill(role):
        return dict(
            episode_fill_role=role,
            fill_id=role,
            decision_id=role,
            decision_evidence={
                "cursor": role,
                "schema": "paper_original_decision_cursor.v1",
                "scope": "ORIGINAL_ASSESSMENT_AND_POST_DECISION_CURSOR",
            },
            decision_observed_at_utc="2023-11-14T22:20:00Z",
        )

    m = dict(
        authority="NONE",
        execution_environment="INTERNAL_SIMULATED_EXECUTION",
        repository_sha=REV,
        session_id=root.name,
        lane_id=cfg["lane"],
        instrument_id=cfg["canonical_instrument_id"],
        venue_native_id=cfg["native_instrument_id"],
        episode_id="first",
        realized_pnl="1.25",
        funding_pnl="-0.10",
        fees="0.20",
        slippage_already_reflected_in_fill_prices="0.05",
        simulated_net_pnl="0.95",
        currency="USDT",
        observed_at_utc="2023-11-14T22:40:00Z",
        fill_bindings=[fill("OPEN"), fill("CLOSE")],
        outcome_digest="abc",
    )

    def read(path, eid, *, expected_lane_id, include_decision_evidence):
        assert (
            path == root
            and eid == "first"
            and include_decision_evidence
            and expected_lane_id == cfg["lane"]
        )
        return m

    monkeypatch.setattr(
        review,
        "closed_paper_episode_ids_v1",
        lambda path: ("first", "first") if change == "duplicate" else ("first",),
    )
    monkeypatch.setattr(review, "read_paper_episode_outcome_v1", read)
    if change == "swap":
        m["session_id"] = s.run.session(7 - slot)
    if change == "missing_fee":
        m.pop("fees")
    if change == "slippage_twice":
        m["simulated_net_pnl"] = "0.90"
    if change == "wrong_unit":
        m["currency"] = "USDC"
    if change == "no_decision":
        m["fill_bindings"][0]["decision_evidence"] = None

    def inspect():
        return review._paper(
            root, cfg, s.run, slot, "BLOCKED" if change == "blocked" else "WINDOW_ENDED_OCCUPIED"
        )

    if change == "ok":
        result = inspect()
        assert (
            result["episodes"][0]["review_key"]
            and result["episodes"][0]["currency"] == "USDT"
            and result["episodes"][0]["known_at"] is None
        )
        assert (
            result["open_successor_excluded"] and "simulated_net_pnl" not in result["episodes"][0]
        )
    elif change in ("open", "blocked"):
        assert not inspect()["episodes"]
    else:
        with pytest.raises((KeyError, ValueError)):
            inspect()


def test_no_automatic_change_if_learning_policy_is_lifted(series, monkeypatch):
    monkeypatch.setattr(review, "require_learning_surface_v1", lambda _: None)
    with pytest.raises(ValueError, match="LEARNING_POLICY_CHANGED"):
        report(series)


@pytest.mark.parametrize("state", ["QUEUED", "STARTING", "BLOCKED", "EXPIRED", "UNCERTAIN"])
def test_unconfirmed_sibling_is_never_a_measurement(series, state):
    with sqlite3.connect(series.j.db) as db:
        db.execute("UPDATE jobs SET state=? WHERE slot=2", (state,))
    slots = report(series)
    assert slots["2"]["status"] == "NO_CONFIRMED_RETURN"
    assert slots["5"]["status"] == "NO_FILL"


def test_reconciliation_preserves_the_original_session_and_does_not_repeat_a_fill(series):
    with sqlite3.connect(series.j.db) as db:
        for slot in (1, 5):
            final = db.execute(
                "SELECT run,slot,reason,at FROM events WHERE slot=? AND state='RETURNED'", (slot,)
            ).fetchone()
            db.execute(
                "UPDATE events SET state='UNCERTAIN',reason='INTERRUPTED' WHERE slot=? AND state='RETURNED'",
                (slot,),
            )
            db.execute(
                "INSERT INTO events(run,slot,reason,at,state) VALUES(?,?,?,?,'RECONCILED')", final
            )
            db.execute("UPDATE jobs SET state='RECONCILED' WHERE slot=?", (slot,))
    slots = report(series)
    assert slots["1"]["status"] == "O4_PENDING" and slots["5"]["status"] == "NO_FILL"


def test_premature_paper_return_is_not_a_complete_window(series):
    with sqlite3.connect(series.j.db) as db:
        db.execute("UPDATE events SET at=? WHERE slot=2 AND state='RETURNED'", (NOW + 3601,))
        db.execute("UPDATE jobs SET updated=? WHERE slot=2", (NOW + 3601,))
    assert report(series)["2"]["reason"] == "PREMATURE_PAPER_RETURN"


@pytest.mark.parametrize("slot", [1, 4])
def test_substituted_shadow_profile_is_blocked(series, slot):
    root = series.j.root / series.run.session(slot)
    path = root / "LANE_1/slot.json" if slot == 1 else root / "slot-gebunden.json"
    save(path, dict(review._read(path), session_id="legacy"))
    assert report(series)[str(slot)]["status"] == "SOURCE_REVIEW_BLOCKED"
