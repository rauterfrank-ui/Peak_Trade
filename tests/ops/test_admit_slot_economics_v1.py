"""Branch B integration with isolated receiver, real ranking/journal and controlled source owners."""

from datetime import datetime, timezone
import hashlib
from itertools import combinations
import json
import sqlite3

import pytest

from scripts.ops import admit_slot_economics_v1 as b
from scripts.ops import scheduled_learning_economics_v1 as study
from scripts.ops.scheduled_test_slots_v1 import __main__ as cli
from scripts.ops.scheduled_test_slots_v1 import journal
from tests.ops.test_five_slot_schedule_i42_v1 import choose
from src.learning.deterministic_decision_outcome_v0 import (
    self_learning_provenance_eligibility_v1 as gate,
)
from tests.ops.test_prepare_scheduled_learning_v1 import (
    GO,
    NOW,
    REV,
    approved as approved,
    env as env,
    series as series,
    hashes,
    save,
    report,
)

pytestmark = pytest.mark.usefixtures("n1_path_reservation")


@pytest.fixture
def tmp_path(tmp_path_factory):
    path = tmp_path_factory.mktemp("branch") / "scheduled-test-slots-v1"
    path.mkdir()
    return path


def utc(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat()


def evidence(s, slot):
    root = s.j.root / s.run.session(slot)
    state = root / "Zustand" / root.name if slot == 1 else root
    return state / "sources/shadow" / root.name / "evidence"


def shadow(s, slot, *, late=False):
    e = evidence(s, slot)
    m = b.source._read(e / "session_manifest.json")
    clock = dict(
        market_sequence=1,
        mark_event_ts_unix=NOW + 1,
        mark_receive_ts_unix=NOW + 1.1,
        decision_input_available_ts_unix=NOW + 1.2,
        canonical_decision_time_utc=utc(NOW + 2),
        decision_cycle_ts_unix=NOW + 1 if late else NOW + 2,
    )
    cycle = dict(
        canonical_market_context_typed_estimate_present=True,
        ddo_capture=dict(
            cycle_id="capture", record_ids=["d"], durable_ok=True, unpersisted_record_count=0
        ),
        session_id=s.run.session(slot),
        shadow_decision_timing=clock,
        instrument_id=m["canonical_instrument_id"],
        decision_outcome="hold",
        portfolio_snapshot=dict(state=dict(positions={})),
        config_digest="config",
    )
    mark = dict(
        sequence=1,
        canonical_instrument_id=m["canonical_instrument_id"],
        venue_instrument_id=m["venue_instrument_id"],
        mapping_digest="mapping",
        mark_price_field="markPx",
        mark_px=100,
        event_ts_unix=NOW + 1,
        mark_receive_ts_unix=NOW + 1.1,
    )
    pins = []
    for name, obj in [
        (b.BRIDGE_CYCLE_LEDGER_FILENAME, cycle),
        ("market_data_sequence.jsonl", mark),
    ]:
        save(e / name, obj)
        pins.append(hashlib.sha256((e / name).read_bytes()).hexdigest() + "  " + name)
    (e / "evidence_manifest.sha256").write_text("\n".join(pins))


@pytest.fixture
def branch(series, monkeypatch):
    s = series
    state = s.folder.parent
    for name, value in dict(
        STATE=state,
        SOURCE=s.folder,
        STORE=state / "scheduled-slot-economics-v1",
        APPROVAL=GO,
        github=cli.github,
        time=s.clock,
    ).items():
        monkeypatch.setattr(b, name, value)
    save(s.folder / "status.json", dict(state="POLL_OK", revision=REV, utc=utc(s.clock.now)))
    for slot in (1, 4):
        shadow(s, slot)
    verify = b.source.verify_wallclock_evidence_bundle_v1

    def pinned(**kw):
        checked = verify(**kw)
        raw = (kw["evidence_root"] / "evidence_manifest.sha256").read_bytes()
        checked.selected_shadow_decision["shadow_manifest_sha256"] = hashlib.sha256(raw).hexdigest()
        return checked

    monkeypatch.setattr(b.source, "verify_wallclock_evidence_bundle_v1", pinned)
    s.decision = utc(NOW + 2).replace("+00:00", "Z")
    s.a = state / "scheduled-learning-v1"
    s.a.mkdir()
    save(s.a / "admitted.json", {"foreign": True})
    return s


def closed(s, monkeypatch):
    data = {}
    for slot in (2, 5):
        root = s.j.root / s.run.session(slot)
        cfg = b.source._read(root / "paper-profile.json")["ranked_config"]
        save(root / "opening-fill.json", dict(fill_id="first"))
        reason = "WINDOW_ENDED_OCCUPIED"
        save(
            root / "closeout.json",
            dict(
                status=reason,
                authority="NONE",
                orders_sent=0,
                permits_created=0,
                last_booking=dict(status="NET_REVERSAL_BOOKED"),
            ),
        )
        with sqlite3.connect(s.j.db) as db:
            for table in ("jobs", "events"):
                db.execute(
                    f"UPDATE {table} SET reason=? WHERE slot=? AND state='RETURNED'", (reason, slot)
                )
        data[root] = {}
        for i in range(2):

            def fill(k, role):
                return dict(
                    episode_fill_role=role,
                    fill_id=f"fill{k}",
                    decision_id=f"d{k}",
                    fill_event_at_utc=utc(NOW + 11 + k * 100),
                    decision_observed_at_utc=utc(NOW + 10 + k * 100),
                    decision_evidence=dict(
                        cursor=f"c{k}",
                        schema="paper_original_decision_cursor.v1",
                        scope="ORIGINAL_ASSESSMENT_AND_POST_DECISION_CURSOR",
                    ),
                )

            eid = f"e{i}"
            data[root][eid] = dict(
                authority="NONE",
                execution_environment="INTERNAL_SIMULATED_EXECUTION",
                repository_sha=REV,
                session_id=root.name,
                lane_id=cfg["lane"],
                instrument_id=cfg["canonical_instrument_id"],
                venue_native_id=cfg["native_instrument_id"],
                episode_id=eid,
                realized_pnl="1.25",
                funding_pnl="-0.10",
                fees="0.20",
                slippage_already_reflected_in_fill_prices="0.05",
                simulated_net_pnl="0.95",
                currency="USDT",
                observed_at_utc=utc(NOW + 111 + i * 100),
                fill_bindings=[fill(i, "OPEN"), fill(i + 1, "CLOSE")],
                outcome_digest=f"digest{i}",
            )
    monkeypatch.setattr(b.source, "closed_paper_episode_ids_v1", lambda root: list(data[root]))
    monkeypatch.setattr(
        b.source, "read_paper_episode_outcome_v1", lambda root, eid, **kw: data[root][eid]
    )
    # This fixture replaces the Paper archive owner with synthetic cursor-only episodes.
    # The actual booking reader is exercised in the two independent Paper host tests.
    from types import SimpleNamespace

    monkeypatch.setattr(
        b,
        "PaperExecutions",
        lambda *args: SimpleNamespace(episode=lambda m: dict(test_episode=m["episode_id"])),
    )
    return data


def run(s, publish=True):
    return b.inspect_series(s.run.id, REV, publish=publish)["slots"]


@pytest.fixture
def receiver(env, monkeypatch):
    env.j = journal.Journal(env.folder / "receiver")
    env.clock.now = NOW - 1
    env.j.initialize(3600)
    env.clock.now = NOW + 1
    state = env.folder.parent
    monkeypatch.setattr(b, "STATE", state)
    monkeypatch.setattr(b, "SOURCE", env.folder)
    monkeypatch.setattr(b, "STORE", state / "scheduled-slot-economics-v1")
    monkeypatch.setattr(b, "time", env.clock)
    monkeypatch.setattr(b, "github", cli.github)
    save(env.folder / "status.json", dict(state="POLL_OK", revision=REV, utc=utc(env.clock.now)))
    return env


@pytest.mark.parametrize(
    "slots", [group for n in range(1, 6) for group in combinations(journal.ALL_SLOTS, n)]
)
def test_frozen_plan_filters_before_collection_and_comparison(receiver, monkeypatch, slots):
    s = receiver
    choose(s, *slots)
    cli.poll(s.j, REV)
    # A later local selection must not retrospectively change this run.
    choose(s, 3 if slots != (3,) else 1)
    expected = [k for k in (1, 2, 4, 5) if k in slots]
    jobs, deadline = b._source_jobs(s.run)
    assert list(jobs) == expected and deadline == NOW + 3600
    calls = []
    collect = b._collect

    def trace(run, slot, job, *args):
        calls.append(slot)
        assert job["session"] == run.session(slot)
        return collect(run, slot, job, *args)

    monkeypatch.setattr(b, "_collect", trace)
    check = b.inspect_series(s.run.id, REV, publish=True)
    assert calls == expected and check["authority"] == "NONE"
    assert check["slots"] == {
        str(k): (
            dict(status="NO_CONFIRMED_RETURN", job_state="QUEUED", admitted=False)
            if k in expected
            else dict(status="NOT_REQUESTED", admitted=False)
        )
        for k in b.ROLES
    }
    assert [p["slots"] for p in check["comparison"]["pairs"]] == [
        list(pair) for pair in combinations(expected, 2)
    ]
    for k in (*journal.ALL_SLOTS, True, 1.0, "2", 6):
        ready = type(k) is int and k in expected
        reason = "STUDY_SOURCE_NOT_READY" if ready else "STUDY_SLOT_NOT_REQUESTED"
        with pytest.raises(ValueError, match=reason):
            study._projection(s.run, k)
    assert calls == expected * 2 and not b.STORE.exists()


@pytest.mark.parametrize(
    "damage",
    [
        "UPDATE slot_plans_v1 SET requested='[2,3]'",
        "UPDATE slot_plans_v1 SET requested='[true,3]'",
        "UPDATE slot_plans_v1 SET source='foreign'",
        "UPDATE slot_plans_v1 SET session='other'",
        "UPDATE slot_plans_v1 SET state='NOT_REQUESTED'",
        "UPDATE jobs SET state='NOT_REQUESTED' WHERE slot=1",
        "UPDATE jobs SET seconds=7201 WHERE slot=5",
        "DELETE FROM jobs WHERE slot=4",
        "UPDATE runs SET deadline=deadline+1",
    ],
)
def test_changed_plan_or_job_never_reaches_b(receiver, monkeypatch, damage):
    s = receiver
    choose(s, 1, 3)
    cli.poll(s.j, REV)
    with s.j.transaction() as db:
        db.execute(damage)
    monkeypatch.setattr(b, "_collect", lambda *args: pytest.fail("unbound source"))
    with pytest.raises(ValueError):
        run(s)
    with pytest.raises(ValueError):
        study._projection(s.run, 1)
    assert not b.STORE.exists()


def test_separate_four_slot_readback(branch, monkeypatch):
    s = branch
    closed(s, monkeypatch)
    before = report(s), hashes(s.folder), hashes(s.a)
    check = b.inspect_series(s.run.id, REV)
    preview = check["slots"]
    summary = check["comparison"]
    assert summary["independent_validation"] is False
    assert summary["capital_return"]["status"] == "UNAVAILABLE"
    assert [pair["slots"] for pair in summary["pairs"]] == [
        [1, 2],
        [1, 4],
        [1, 5],
        [2, 4],
        [2, 5],
        [4, 5],
    ]
    assert all("NO_OBSERVED_COSTS" in pair["exclusions"] for pair in summary["pairs"])
    assert all(not pair["shared_cost_bases"] for pair in summary["pairs"])
    assert all(v["status"] == "B_SOURCE_VERIFIED" for v in preview.values()), preview
    assert not b.STORE.exists()
    first = run(s)
    assert all(v["admitted"] for v in first.values()), first
    saved = hashes(b.STORE)
    s.clock.now += 10
    assert run(s) == first and saved == hashes(b.STORE)
    assert before == (report(s), hashes(s.folder), hashes(s.a))
    assert gate._scheduled_case.get() is None
    for k, result in first.items():
        slot = int(k)
        receipt = json.loads(
            (b.STORE / s.run.session(slot) / (result["key"] + ".json")).read_bytes()
        )
        packet = receipt["packet"]
        assert packet["identity"]["purpose"] == b.ROLES[slot]
        assert packet["authority"] == "NONE"
        assert b.digest(packet) == result["digest"]
        with pytest.raises(ValueError):
            gate.require_learning_surface_v1(packet["identity"]["surface"])
        if slot in (1, 4):
            assert packet["source"]["outcome"] is None
            assert packet["source"]["observations"][0]["mark"] == "100"
            assert packet["identity"]["contract_version"] == 5
            assert packet["source"]["observations"][0]["execution"] is None
            action = packet["source"]["observations"][0]["position_action"]
            assert action["lane"] == f"LANE_{slot}"
            assert action["kind"] == "NO_FILL" and action["exit_cause"] is None
        else:
            assert packet["identity"]["contract_version"] == 4
            assert all(
                e["execution"]["test_episode"] == e["episode"] for e in packet["source"]["episodes"]
            )
            assert all(
                e["costs"] == dict(status="UNAVAILABLE", reason="MISSING_LEG_ALLOCATION")
                for e in packet["source"]["episodes"]
            )
            assert [x["net"] for x in packet["source"]["episodes"]] == ["0.95", "0.95"]


def test_no_fill_and_unripe_o4(branch):
    r = run(branch)
    assert [r[k]["status"] for k in ("2", "5")] == ["NO_FILL"] * 2
    assert r["1"]["admitted"] and r["4"]["admitted"]
    assert report(branch)["1"]["status"] == "O4_PENDING"
    assert len(list(b.STORE.glob("*/*.json"))) == 2


@pytest.mark.parametrize(
    "damage",
    ["manifest", "late", "cost", "foreign", "clock", "receipt", "duplicate", "stale_revision"],
)
def test_damage_is_local(branch, monkeypatch, damage):
    s = branch
    data = closed(s, monkeypatch)
    paper = data[s.j.root / s.run.session(2)]["e0"]
    bad = "2"
    if damage == "manifest":
        (evidence(s, 1) / "market_data_sequence.jsonl").write_text("{}")
        bad = "1"
    if damage == "late":
        shadow(s, 4, late=True)
        bad = "4"
    if damage == "cost":
        paper["simulated_net_pnl"] = "0.90"
    if damage == "foreign":
        paper["lane_id"] = "LANE_5"
    if damage == "clock":
        paper["observed_at_utc"] = utc(NOW + 8000)
    if damage == "stale_revision":
        paper["repository_sha"] = "f" * 40
    if damage == "duplicate":
        monkeypatch.setattr(
            b.source,
            "closed_paper_episode_ids_v1",
            lambda root: ["e0", "e0"] if root.name.endswith("s2") else ["e0", "e1"],
        )
    if damage == "receipt":
        first = run(s)
        path = b.STORE / s.run.session(2) / (first["2"]["key"] + ".json")
        old = json.loads(path.read_bytes())
        old["packet"]["native"] = "foreign"
        save(path, old)
    check = b.inspect_series(s.run.id, REV, publish=True)
    r = check["slots"]
    for pair in check["comparison"]["pairs"]:
        assert ("MISSING_VERIFIED_SOURCE" in pair["exclusions"]) == (int(bad) in pair["slots"])
    assert r[bad]["status"] == "BLOCKED" and not r[bad]["admitted"], r
    assert all(v["admitted"] for k, v in r.items() if k != bad), r


@pytest.mark.parametrize("damage", ["alias", "pause", "receiver", "attempt", "source", "stale"])
def test_shared_rejection(branch, damage):
    s = branch
    if damage == "alias":
        b.STORE.symlink_to(s.a)
    if damage == "pause":
        (s.folder / "PAUSE").touch()
    if damage == "receiver":
        s.clock.now += 181
    if damage == "attempt":
        s.data["run_attempt"] = 0
    if damage == "source":
        s.data["event"] = "workflow_dispatch"
    if damage == "stale":
        s.data["head_sha"] = "a" * 40
    before = hashes(s.a)
    with pytest.raises(ValueError):
        run(s)
    assert hashes(s.a) == before


@pytest.mark.parametrize("series", ["five"], indirect=True)
def test_clock_rollback_before_first_b_write_keeps_retry_and_a_projection_possible(
    branch, monkeypatch
):
    s = branch
    closed(s, monkeypatch)
    originals = hashes(s.folder), hashes(s.a)
    cases = {slot: study._projection(s.run, slot) for slot in b.ROLES}
    for slot, case in cases.items():
        path = b.STORE / s.run.session(slot) / (case["key"] + ".json")
        returned = case["packet"]["returned_at"]
        with monkeypatch.context() as mp:
            mp.setattr(s.clock, "now", returned - 0.5)
            with pytest.raises(ValueError, match="B_CLOCK_MISMATCH"):
                b._publish(case, s.run, slot)
        assert not path.exists()
        assert study._projection(s.run, slot) == case
    s.data["run_attempt"] = 2
    admitted = run(s)
    retry = journal.Run.from_github(s.data, REV)
    for slot, case in cases.items():
        receipt = b.source._read(b.STORE / retry.session(slot) / (case["key"] + ".json"))
        assert receipt["first_attempt_seen"] == 2
        assert admitted[str(slot)]["known_at_unix"] == s.clock.now
        assert study._projection(retry, slot) == case
    saved = hashes(b.STORE)
    s.clock.now += 1
    assert run(s) == admitted and hashes(b.STORE) == saved
    assert (hashes(s.folder), hashes(s.a)) == originals


@pytest.mark.parametrize("series", ["five"], indirect=True)
def test_preexisting_early_b_receipt_stays_blocked_and_unchanged(branch):
    s = branch
    result = run(s)["4"]
    case = study._projection(s.run, 4)
    path = b.STORE / s.run.session(4) / (result["key"] + ".json")
    receipt = json.loads(path.read_bytes())
    receipt["known_at_unix"] = receipt["packet"]["returned_at"] - 0.5
    receipt.pop("receipt_digest")
    receipt["receipt_digest"] = b.digest(receipt)
    save(path, receipt)
    before = path.read_bytes()
    with pytest.raises(ValueError, match="B_READBACK_CONFLICT"):
        b._publish(case, s.run, 4)
    with pytest.raises(ValueError, match="STUDY_B_CONFLICT"):
        study._projection(s.run, 4)
    assert path.read_bytes() == before


@pytest.mark.parametrize("series", ["five"], indirect=True)
def test_a_and_b_require_the_same_first_attempt_on_readback(branch):
    s = branch
    sources = run(s)
    case = study._projection(s.run, 4)
    path = b.STORE / s.run.session(4) / (sources["4"]["key"] + ".json")
    original = path.read_bytes()
    for first in (True, 1.0, False, 0, 2, "1", None):
        receipt = json.loads(original)
        receipt["first_attempt_seen"] = first
        receipt.pop("receipt_digest")
        receipt["receipt_digest"] = b.digest(receipt)
        save(path, receipt)
        before = path.read_bytes()
        with pytest.raises(ValueError, match="B_READBACK_CONFLICT"):
            b._publish(case, s.run, 4)
        with pytest.raises(ValueError, match="STUDY_B_CONFLICT"):
            study._projection(s.run, 4)
        assert path.read_bytes() == before
    path.write_bytes(original)
    assert b._publish(case, s.run, 4)["admitted"]
    assert study._projection(s.run, 4) == case


def test_new_attempt_reuses_b_receipts(branch):
    first = run(branch)
    assert first["1"]["admitted"]
    branch.data["run_attempt"] = 2
    branch.clock.now += 5
    assert run(branch) == first


def test_repeated_closing_fill_not_a_second_sample(branch, monkeypatch):
    s = branch
    data = closed(s, monkeypatch)
    data[s.j.root / s.run.session(2)]["e1"]["fill_bindings"][1]["fill_id"] = "same-close"
    data[s.j.root / s.run.session(2)]["e0"]["fill_bindings"][1]["fill_id"] = "same-close"
    result = run(s)
    assert not result["2"]["admitted"] and result["5"]["admitted"]


@pytest.mark.parametrize("kind", ["blocked", "open", "pending"])
def test_never_infer_zero_return(branch, kind):
    s = branch
    root = s.j.root / s.run.session(2)
    if kind == "pending":
        with sqlite3.connect(s.j.db) as db:
            db.execute("UPDATE jobs SET state='UNCERTAIN' WHERE slot=2")
        expected = "NO_CONFIRMED_RETURN"
    else:
        status = "BLOCKED" if kind == "blocked" else "WINDOW_ENDED_OCCUPIED"
        save(root / "opening-fill.json", dict(fill_id="first"))
        save(
            root / "closeout.json",
            dict(
                status=status,
                orders_sent=0,
                permits_created=0,
                authority="NONE",
                last_booking=dict(
                    status="NET_REVERSAL_BOOKED" if kind == "blocked" else "FIRST_FILL_BOOKED"
                ),
            ),
        )
        with sqlite3.connect(s.j.db) as db:
            for table in ("events", "jobs"):
                db.execute(
                    f"UPDATE {table} SET reason=? WHERE slot=2 AND state='RETURNED'", (status,)
                )
        expected = "PAPER_BLOCKED" if kind == "blocked" else "OPEN_POSITION_ONLY"
    result = run(s)
    assert result["2"]["status"] == expected and not result["2"]["admitted"]
    assert not (b.STORE / root.name).exists()
    assert result["4"]["admitted"]


def test_b_writer_failure_does_not_change_a(branch, monkeypatch):
    s = branch
    before = report(s), hashes(s.folder), hashes(s.a)
    writer = b.immutable_json_v1

    def fail_first(path, receipt):
        if receipt["packet"]["identity"]["slot"] == 1:
            raise OSError("TEST_FAILURE")
        writer(path, receipt)

    monkeypatch.setattr(b, "immutable_json_v1", fail_first)
    r = run(s)
    assert r["1"]["status"] == "BLOCKED" and r["4"]["admitted"]
    assert before == (report(s), hashes(s.folder), hashes(s.a))
    monkeypatch.setattr(b, "immutable_json_v1", writer)
    assert run(s)["1"]["admitted"]


def test_cannot_use_receipt_in_place_of_original(branch):
    s = branch
    first = run(s)
    assert first["1"]["admitted"]
    (evidence(s, 1) / "market_data_sequence.jsonl").unlink()
    second = run(s)
    assert not second["1"]["admitted"] and second["4"] == first["4"]


def test_branch_path_alias_and_hardlink(branch):
    s = branch
    first = run(s)
    assert first["1"]["admitted"]
    before = hashes(s.a)
    (b.STORE / "bad").hardlink_to(s.a / "admitted.json")
    with pytest.raises(ValueError):
        run(s)
    assert before == hashes(s.a)


@pytest.mark.parametrize("slot", [1, 4])
@pytest.mark.parametrize("issue", ["untyped", "missing", "foreign", "unbooked", "ambiguous"])
def test_contradictory_shadow_action_blocks_only_its_slot(branch, monkeypatch, slot, issue):
    s = branch
    closed(s, monkeypatch)
    root = evidence(s, slot)
    ledger = root / b.BRIDGE_CYCLE_LEDGER_FILENAME
    row = json.loads(ledger.read_bytes())
    if issue == "untyped":
        row.update(canonical_market_context_typed_estimate_present=False, fill_id="hidden")
    elif issue == "missing":
        row.update(fill_id="dangling")
    elif issue == "foreign":
        row.update(ranked_shadow_first_purchase=dict(lane_id=f"LANE_{5 - slot}"))
    elif issue == "unbooked":
        row["portfolio_snapshot"]["state"]["positions"][row["instrument_id"]] = dict(quantity="5")
    else:
        row.update(ranked_shadow_reversal={}, ranked_shadow_exit={})
    # Re-pin so the rejection must come from the action reader, not the file checksum.
    manifest = root / "evidence_manifest.sha256"
    old = hashlib.sha256(ledger.read_bytes()).hexdigest()
    save(ledger, row)
    manifest.write_text(
        manifest.read_text().replace(old, hashlib.sha256(ledger.read_bytes()).hexdigest())
    )
    before = hashes(s.folder), hashes(s.a)
    results = run(s)
    assert results[str(slot)]["status"] == "BLOCKED"
    assert not (b.STORE / s.run.session(slot)).exists()
    assert all(r["admitted"] for k, r in results.items() if k != str(slot))
    assert before == (hashes(s.folder), hashes(s.a))


@pytest.mark.parametrize("slot", [1, 4])
def test_shadow_action_readback_is_versioned_and_immutable(branch, slot):
    s = branch
    first = run(s)
    receipt = b.STORE / s.run.session(slot) / (first[str(slot)]["key"] + ".json")
    record = json.loads(receipt.read_bytes())
    identity = record["packet"]["identity"]
    version = 5
    assert identity["contract_version"] == version
    assert b.digest(dict(identity, contract_version=version - 1)) != record["key"]
    # Recompute both hashes. Even a self-consistent substitution must fail original readback.
    record["packet"]["source"]["observations"][0]["position_action"]["kind"] = "NET_REVERSAL"
    record["content_digest"] = b.digest(record["packet"])
    del record["receipt_digest"]
    record["receipt_digest"] = b.digest(record)
    save(receipt, record)
    before = hashes(b.STORE)
    result = run(s)
    assert result[str(slot)]["status"] == "BLOCKED"
    assert result[str(5 - slot)] == first[str(5 - slot)]
    assert hashes(b.STORE) == before


@pytest.mark.parametrize("lane", [1, 4])
@pytest.mark.parametrize("remaining", [0, 3])
def test_risk_reduction_wins_over_triggered_timer(lane, remaining):
    """Projection only. The already selected cause and the booked quantity are separate."""
    from decimal import Decimal

    reader = b.ShadowActions(lane, "session", "asset")
    reader.contracts, reader.multiplier = Decimal(5), Decimal("0.1")
    reader.previous = reader.opening = "open"
    reader.seen.add("open")
    quantity = str(5 - remaining)
    base = str(Decimal(quantity) * reader.multiplier)
    reasons = ["hard_risk_reduction", "risk_limit"]
    ids = dict(
        session_id="session",
        instrument_id="asset",
        cycle_id="c",
        cycle_index=2,
        decision_id="d",
        intent_id="i",
    )
    core = dict(
        decision_id="core",
        decision_outcome="reduce",
        reason_codes=sorted(reasons),
        decision_precedence_trace=["hard_risk", "hard_risk_exit"],
    )
    fill = dict(
        **ids,
        fill_id="reduce",
        side="SELL",
        quantity=base,
        quantity_contracts=quantity,
        closing_opening_fill_id="open",
    )
    receipt = dict(
        status="FILLED",
        fill_id="reduce",
        side="SELL",
        opening_fill_id="open",
        position_before_contracts="5",
        position_after_contracts=str(remaining),
        quantity_contracts=quantity,
        core_decision_id="core",
        core_decision=json.dumps(core),
    )
    cycle = dict(
        **ids,
        decision_outcome="reduce",
        reason_codes=reasons,
        fill_id="reduce",
        fill=fill,
        ranked_shadow_exit=receipt,
        intended_action=dict(
            **ids,
            intent_action="REDUCE",
            intended_side="SELL",
            intended_quantity=base,
            reason_codes=reasons,
        ),
        cap65_exit_producers=dict(
            time_exit=dict(exit_class="time_exit", triggered=True, reason_code="time_limit"),
            hard_risk_reduction=dict(
                exit_class="hard_risk_exit", triggered=True, reason_code="risk_limit"
            ),
        ),
        portfolio_snapshot=dict(
            applied_fill_ids=["open", "reduce"],
            state=dict(positions=dict(asset=dict(quantity=str(remaining * reader.multiplier)))),
        ),
    )
    action = reader.observe(cycle)
    assert action["kind"] == ("REDUCE" if remaining else "CLOSE")
    assert action["time_exit_signal"]["triggered"] is True
    assert action["exit_cause"]["reason_code"] == "risk_limit"
    assert action["closed_contracts"] == quantity and action["opened_contracts"] == "0"


@pytest.mark.parametrize("slot", [2, 5])
def test_unavailable_costs_cannot_be_promoted_in_receipt(branch, monkeypatch, slot):
    s = branch
    closed(s, monkeypatch)
    first = run(s)
    path = b.STORE / s.run.session(slot) / (first[str(slot)]["key"] + ".json")
    record = json.loads(path.read_bytes())
    original = record["packet"]
    version = 4
    assert original["identity"]["contract_version"] == version
    assert b.digest(dict(original["identity"], contract_version=version - 1)) != record["key"]
    episode = original["source"]["episodes"][0]
    assert episode["costs"]["status"] == "UNAVAILABLE"
    episode["costs"] = dict(status="OBSERVED", basis_digest="0" * 64, fee_bps_on_turnover="0")
    record["content_digest"] = b.digest(original)
    del record["receipt_digest"]
    record["receipt_digest"] = b.digest(record)
    save(path, record)
    before = hashes(b.STORE)
    check = b.inspect_series(s.run.id, REV, publish=True)
    for lane, result in check["slots"].items():
        if lane == str(slot):
            assert result["status"] == "BLOCKED"
        else:
            assert result == first[lane]
    assert all(
        "MISSING_VERIFIED_SOURCE" in p["exclusions"]
        for p in check["comparison"]["pairs"]
        if slot in p["slots"]
    )
    assert hashes(b.STORE) == before
