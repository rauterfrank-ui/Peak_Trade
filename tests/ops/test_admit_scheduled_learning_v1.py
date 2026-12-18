"""Offline-only. Replace the archive boundary, retain the native DDO writers and consumers."""

import json
from datetime import datetime, timezone
from tests.ops.test_prepare_scheduled_learning_v1 import series as series, GO
from tests.ops.test_scheduled_test_slots_v1 import env as env, approved as approved
from scripts.ops.scheduled_test_slots_v1 import __main__ as cli
from contextlib import nullcontext
from types import SimpleNamespace
import pytest
from scripts.ops import admit_scheduled_learning_v1 as a
from scripts.ops.scheduled_test_slots_v1.journal import Run
from src.learning.deterministic_decision_outcome_v0.decision_event_v0 import build_decision_event_v0
from tests.learning.test_ddo_o4_n_bars_productive_chain_v1 import _decision, _snapshot
from tests.ops.test_prepare_scheduled_learning_v1 import hashes

pytestmark = pytest.mark.usefixtures("n1_path_reservation")

RUN = Run(123, "a" * 40, 1777777777, 1)
START = "2026-09-01T12:00:00Z"
END = "2026-09-01T14:00:00Z"
REF = "dec-chain-0001"


@pytest.fixture
def case(tmp_path, monkeypatch):
    folder = tmp_path.resolve()
    monkeypatch.setattr(a, "STORE", folder / "store")
    monkeypatch.setattr(a, "BASE", folder / "receiver-deployment")
    monkeypatch.setattr(a, "time", SimpleNamespace(time=lambda: a._stamp(END) + 30))
    return folder


def sample(slot):
    return dict(
        job_state="RETURNED",
        policy=a.gate.TEST_SOURCE_EXCLUDED,
        session=RUN.session(slot),
        surface=a.SURFACES[slot],
        initial_selection="n5",
        instrument="ETH-USD-SWAP-CANON",
        native="ETH-USD-SWAP",
    )


def paper_case(slot, monkeypatch):
    row = sample(slot)
    item = dict(
        review_key="d" * 64,
        opening_decision=REF,
        digest="e" * 64,
        episode="simulated-accounting:" + "b" * 64,
        decision_at=START,
        close_at=END,
        currency="USD",
    )
    row.update(
        status="CLOSED_EPISODES_FOR_REVIEW",
        episodes=[item],
        horizon=a.review.SIMULATED_POSITION_LIFECYCLE_V1,
        metric=a.review.NET_PNL_QUOTE_CURRENCY_V1,
    )
    opening = dict(
        decision_id=REF,
        decision_sha256="b" * 64,
        decision_config_sha256="c" * 64,
        trading_epoch="1",
        decision_observed_at_utc=START,
        cycle_id="cycle-000001",
        fill_id="first",
    )
    measurement = dict(
        session_id=row["session"],
        repository_sha=RUN.sha,
        venue_native_id=row["native"],
        instrument_id=row["instrument"],
        source_tree_sha256="a" * 64,
        episode_id=item["episode"],
        currency="USD",
        observed_at_utc=END,
        outcome_digest=item["digest"],
        fill_bindings=[opening, dict(fill_id="close")],
    )
    for m in [a.review, a.paper]:
        monkeypatch.setattr(m, "read_paper_episode_outcome_v1", lambda *args, **kw: measurement)
    return row


def shadow_case(slot, monkeypatch):
    row = sample(slot)
    row.update(
        status="O4_DUE_UNVERIFIED",
        review_key="d" * 64,
        decision_ref=REF,
        decision_at=START,
        measurement_start=START,
        measurement_end=END,
        manifest_digest="c" * 64,
        decision_digest="a" * 64,
        input_digest="b" * 64,
        horizon="N_BARS",
    )
    selected = dict(
        session_id=row["session"],
        repository_sha=RUN.sha,
        canonical_instrument_id=row["instrument"],
        venue_instrument_id=row["native"],
        decision_event_ref=REF,
        shadow_manifest_sha256=row["manifest_digest"],
        decision_semantic_digest=row["decision_digest"],
        decision_input_digest=row["input_digest"],
    )
    monkeypatch.setattr(
        a,
        "ranked_shadow_observation_scope_v1",
        lambda path: nullcontext(
            SimpleNamespace(
                session=row["session"],
                instrument=SimpleNamespace(native_id=row["native"], lane_id=f"LANE_{slot}"),
            )
        ),
    )
    snap = _snapshot()
    market = dict(
        request=dict(
            n_bars=2, horizon_start_time_utc=START, o4_interval_id="PT1H", max_end_age_seconds=600
        ),
        measurement={},
        evaluated_at_utc=END,
        source_receipts=[dict(original_bar_json=json.dumps(bar)) for bar in snap["o4_bars"]],
    )
    receipt = dict(
        shadow_decision=selected, market_observation=market, exact_content_digest="e" * 64
    )
    decision = dict(
        build_decision_event_v0(
            _decision(code_sha="a" * 64, config_hash="c" * 64, cycle_id="cycle-000001")
        )
    )
    monkeypatch.setattr(a, "_binding", lambda *args: (None, "a" * 64))
    monkeypatch.setattr(
        a, "capture_public_mark_window_v1", lambda **kwargs: dict(available_at_utc=END)
    )
    monkeypatch.setattr(a, "_shadow_outcome_receipt", lambda args: receipt)
    monkeypatch.setattr(a.shadow, "reverify_shadow_outcome_receipt_v1", lambda **kw: receipt)
    monkeypatch.setattr(
        a.shadow,
        "_original_records",
        lambda *args: ({REF: decision}, SimpleNamespace(trading_epoch=1), False),
    )
    return row


@pytest.mark.parametrize("slot", [2, 5, 1, 4])
def test_original_ledger_export_and_optimization_are_case_bound(case, monkeypatch, slot):
    ispaper = slot in (2, 5)
    row = paper_case(slot, monkeypatch) if ispaper else shadow_case(slot, monkeypatch)
    item = row["episodes"][0] if ispaper else row
    root = a._case_path(RUN, slot, item)
    session = a.BASE / "receiver" / RUN.session(slot)
    prepared = (
        a._paper(RUN, slot, row, item, session, root)
        if ispaper
        else a._shadow(RUN, slot, row, session, root)
    )
    result = a._consume(RUN, slot, row, item, root, prepared)
    assert result["status"] == "ADMITTED_OFFLINE_ONLY"
    saved = a.read_v1(root / "admitted.json")
    assert saved["optimization_admission"]["status"] == a.STATUS_ACCEPTED_OFFLINE_RESEARCH_INPUT
    evidence = saved["learning_evidence"]
    assert evidence["outcome_semantic_class"] == (
        "PAPER_SIMULATED_POSITION_OUTCOME" if ispaper else "SHADOW_COUNTERFACTUAL"
    )
    assert not a.gate.evaluate_self_learning_provenance_eligibility_v1(evidence).admitted
    assert (
        a.validate_canonical_optimization_universe_learning_input_v1(
            a.CanonicalOptimizationUniverseLearningInputRequestV1(learning_evidence=evidence)
        )["status"]
        != a.STATUS_ACCEPTED_OFFLINE_RESEARCH_INPUT
    )
    assert a._slot(RUN, slot, row) == [result]
    before = hashes(root)
    assert a._slot(RUN, slot, row) == [result]
    assert hashes(root) == before


@pytest.mark.parametrize("slot", [1, 2, 4, 5])
def test_substitution_and_failed_handoff_leave_gate_closed(case, monkeypatch, slot):
    row = paper_case(slot, monkeypatch) if slot in (2, 5) else shadow_case(slot, monkeypatch)
    item = row["episodes"][0] if slot in (2, 5) else row
    root = a._case_path(RUN, slot, item)
    session = a.BASE / "receiver" / RUN.session(slot)
    prepared = (
        a._paper(RUN, slot, row, item, session, root)
        if slot in (2, 5)
        else a._shadow(RUN, slot, row, session, root)
    )
    outcome, digest, source, _ = prepared
    with pytest.raises(ValueError, match="UNBOUND_LEARNING"):
        a._consume(RUN, slot, dict(row, native="other"), item, root, prepared)

    def interrupted():
        assert a.gate.evaluate_self_learning_provenance_eligibility_v1(outcome).admitted
        for field in ("code_sha", "config_hash", "decision_event_ref"):
            assert not a.gate.evaluate_self_learning_provenance_eligibility_v1(
                dict(outcome, **{field: "b" * 64})
            ).admitted
        with pytest.raises(ValueError, match="EXCLUDED"):
            a.gate._require_scheduled_handoff(row["surface"], *source, "other")
        with pytest.raises(ValueError, match="EXCLUDED"):
            a.gate.require_learning_surface_v1("TESTNET")
        raise RuntimeError("interrupted")

    with pytest.raises(RuntimeError, match="interrupted"):
        a._consume(RUN, slot, row, item, root, (outcome, digest, source, interrupted))
    assert a.gate._scheduled_case.get() is None and not (root / "admitted.json").exists()
    assert a._slot(RUN, slot, row)[0]["status"] == "ADMITTED_OFFLINE_ONLY"
    (root / "admitted.json").write_text("{}")
    assert a._slot(RUN, slot, row)[0]["status"] == "BLOCKED"
    assert (root / "admitted.json").read_text() == "{}"


@pytest.mark.parametrize("slot", [1, 4])
def test_shadow_wait_expire_and_wrong_bars(case, monkeypatch, slot):
    row = shadow_case(slot, monkeypatch)
    assert a._slot(RUN, slot, dict(row, status="O4_PENDING"))[0]["status"] == "O4_PENDING"
    assert not list(case.rglob("admitted.json"))
    callback = a._shadow_outcome_receipt

    def wrong(args):
        m = callback(args)
        m["market_observation"]["request"]["n_bars"] = 3
        return m

    monkeypatch.setattr(a, "_shadow_outcome_receipt", wrong)
    assert a._slot(RUN, slot, row)[0]["reason"] == "O4_RECEIPT_CHANGED"
    monkeypatch.setattr(a.time, "time", lambda: a._stamp(END) + 601)
    assert a._slot(RUN, slot, row)[0]["reason"] == "O4_OUTSIDE_CAPTURE_WINDOW"
    assert not list(case.rglob("admitted.json"))


@pytest.mark.parametrize(
    "state",
    [
        "NO_FILL",
        "PAPER_BLOCKED",
        "OPEN_POSITION_ONLY",
        "NO_CONFIRMED_RETURN",
        "SOURCE_REVIEW_BLOCKED",
    ],
)
def test_missing_outcome_never_writes(case, state):
    assert a._slot(RUN, 2, dict(status=state))[0]["status"] == state
    assert not a.STORE.exists()


def test_poll_isolates_failed_source_and_denies_stale_receiver(case, monkeypatch):
    a.BASE.mkdir()
    status = a.BASE / "status.json"
    status.write_text(json.dumps(dict(state="POLL_OK", revision=RUN.sha, utc=END)))
    monkeypatch.setattr(a.host, "clean_revision", lambda rev: None)
    monkeypatch.setattr(a, "github", lambda path: dict(commit=dict(sha=RUN.sha)))
    monkeypatch.setattr(a, "checked_run", lambda id, rev: RUN)

    def review(base, revision, approval, run=None):
        if run is None:
            return dict(available_run_ids=[RUN.id])
        return dict(
            slots={
                "1": dict(status="O4_PENDING"),
                "4": dict(status="NO_CONFIRMED_RETURN"),
                "2": paper_case(2, monkeypatch),
                "5": dict(status="NO_FILL"),
            }
        )

    monkeypatch.setattr(a.review, "prepare", review)
    slots = a.poll(RUN.sha)["runs"][RUN.id]
    assert [slots[k][0]["status"] for k in ("1", "2", "4", "5")] == [
        "BLOCKED",
        "ADMITTED_OFFLINE_ONLY",
        "NO_CONFIRMED_RETURN",
        "NO_FILL",
    ]
    monkeypatch.setattr(a.time, "time", lambda: a._stamp(END) + 200)
    with pytest.raises(ValueError, match="RECEIVER_NOT_CURRENT"):
        a.poll(RUN.sha)
    with pytest.raises(ValueError, match="PAUSED_OR_STALE"):
        a.poll("b" * 40)


@pytest.mark.parametrize("series", ["schedule", "manual"], indirect=True)
def test_receiver_series_repeated_polls_do_not_start_or_invent_outcomes(series, monkeypatch):
    s = series
    monkeypatch.setattr(a, "BASE", s.folder)
    monkeypatch.setattr(a, "STORE", s.folder.parent / ("test-learning-" + s.folder.name))
    monkeypatch.setattr(a, "time", s.clock)
    monkeypatch.setattr(a, "github", cli.github)
    monkeypatch.setattr(a, "APPROVAL", GO)
    (s.folder / "status.json").write_text(
        json.dumps(
            dict(
                state="POLL_OK",
                revision=s.run.sha,
                utc=datetime.fromtimestamp(s.clock.now, timezone.utc).isoformat(),
            )
        )
    )
    before = hashes(s.folder)
    completed = set()
    report = a.poll(s.run.sha, completed=completed)
    rows = report["runs"][s.run.id]
    assert [rows[str(k)][0]["status"] for k in (1, 2, 4, 5)] == [
        "O4_PENDING",
        "NO_FILL",
        "O4_PENDING",
        "NO_FILL",
    ], rows
    assert len(list(a.STORE.rglob("window.json"))) == 2 and not completed
    assert a.poll(s.run.sha, completed=completed) == report
    assert not list(a.STORE.rglob("admitted.json"))
    assert hashes(s.folder) == before
    (a.STORE / "PAUSE").touch()
    with pytest.raises(ValueError, match="PAUSED"):
        a.poll(s.run.sha)
