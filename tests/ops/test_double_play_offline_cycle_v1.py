"""Isolated SL10 acceptance, with the canonical owner's own synthetic observations."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime
import json
from pathlib import Path
import shutil
import subprocess
from threading import Event

import pytest

from scripts.ops.prepare_double_play_offline_cycle_v1 import preflight
from src.experiments import double_play_offline_cycle_v1 as cycle
from tests.experiments import test_canonical_automated_offline_research_loop_v1 as fixture

NOW = int(datetime.fromisoformat(fixture._CREATED_AT.replace("Z", "+00:00")).timestamp()) * 10**9
DAY = 86400 * 10**9
PROOFS = {k: cycle.digest(k) for k in cycle.REQUIRED}


def sample(name="sample", delay=0):
    data = fixture._digest(name)
    h = fixture._hypothesis(identity_request=fixture._identity_request(dataset_digest=data))
    c = fixture._candidate(
        fixture._identity(seed=7, strategy_identity="champion.v1", dataset_digest=data)
    )
    req = fixture._request(hypotheses=(h,), champion=c)
    row = dict(
        original=name,
        frozen_ns=NOW - 3,
        known_ns=NOW - 2,
        currency="USD",
        estimate="-0.1",
        net="0.3",
    )
    return cycle.Source(name, NOW - 1, NOW + delay, data, (row,), req)


@pytest.fixture
def root():
    folder = cycle.new_replay()
    try:
        yield folder
    finally:
        shutil.rmtree(folder)


def run(root, *sources, now=NOW, start=NOW, proofs=PROOFS):
    sources = sources or (sample(),)
    return cycle.replay(
        root,
        sources,
        proofs,
        trusted=cycle.digest(cycle.manifest(sources, proofs)),
        now_ns=now,
        slot_start_ns=start,
    )


def test_late_poll_scores_before_development_no_same_session(root, monkeypatch):
    x, y = sample(), sample("later", DAY)
    stages = []
    score = cycle._scores
    owner = cycle.owner.run_canonical_automated_offline_research_loop_v1

    def measure(s):
        stages.append(s.session)
        return score(s)

    def execute(r):
        stages.append("loop")
        return owner(r)

    monkeypatch.setattr(cycle, "_scores", measure)
    monkeypatch.setattr(cycle.owner, "run_canonical_automated_offline_research_loop_v1", execute)
    late = NOW + 2 * DAY
    first = run(root, y, x, now=late)
    assert stages == ["sample", "later", "loop", "loop"]
    assert first["new"] == 2 and first["development"] == []
    assert run(root, x, y, now=late, start=late)["development"] == []
    after = run(root, x, y, now=late + 1, start=late + 1)
    assert after["ack"] == first["ack"] and after["new"] == 0 and stages.count("loop") == 2
    assert [r["session"] for r in after["development"]] == ["sample", "later"]
    for record in after["development"]:
        assert record["scores"][0]["absolute_error"] == "0.4"
        loop = record["loop"]
        assert [s["step_id"] for s in loop["step_results"]] == list(
            cycle.owner.CANONICAL_LOOP_STEPS
        )
        assert loop["overall_status"] == cycle.owner.LOOP_COMPLETE
        assert not loop["automated_runtime_authority"] and loop["promotion_authority"] == "NONE"
        assert loop["reality_gap_record"] and "failure_records" in loop


def test_process_exit_after_persist_before_ack(root, monkeypatch):
    code = """import os,sys
from pathlib import Path
from tests.ops.test_double_play_offline_cycle_v1 import cycle,run
cycle._confirm=lambda *args:os._exit(73)
run(Path(sys.argv[1]))
"""
    child = subprocess.run(["./scripts/pt", "-B", "-c", code, str(root)], check=False)
    assert child.returncode == 73
    record = json.loads((root / "journal").read_bytes())["body"]
    assert record["ack"] is None and len(record["records"]) == 1
    monkeypatch.setattr(
        cycle.owner, "run_canonical_automated_offline_research_loop_v1", lambda req: pytest.fail()
    )
    recovered = run(root, now=NOW + DAY, start=NOW + 1)
    assert recovered["development"] == []
    record["records"][-1]["published_ns"] = NOW + DAY
    assert recovered["new"] == 0 and recovered["ack"] == cycle.digest(record["records"])
    assert run(root, now=NOW + DAY) == recovered


def test_competing_reader_cannot_race_confirmation(root, monkeypatch):
    entered = Event()
    release = Event()
    confirm = cycle._confirm

    def pause(*args):
        entered.set()
        assert release.wait(10)
        return confirm(*args)

    monkeypatch.setattr(cycle, "_confirm", pause)
    with ThreadPoolExecutor() as pool:
        future = pool.submit(run, root)
        try:
            assert entered.wait(10)
            with pytest.raises(BlockingIOError):
                run(root)
        finally:
            release.set()
        assert future.result()["new"] == 1
    assert run(root)["new"] == 0


def test_due_and_missing_inventory(root):
    source = sample(delay=DAY)
    assert run(root, source)["pending"] == 1
    with pytest.raises(ValueError, match="INVENTORY"):
        run(root, sample("another"))
    assert run(root, source, now=NOW + DAY)["new"] == 1


@pytest.mark.parametrize("key", cycle.REQUIRED)
def test_missing_acceptance(root, key):
    with pytest.raises(ValueError, match="PREREQUISITES"):
        run(root, proofs={k: v for k, v in PROOFS.items() if k != key})


def test_change_of_proof_or_reader_requires_review(root, monkeypatch):
    run(root)
    with pytest.raises(ValueError, match="VERSION"):
        run(root, proofs=dict(PROOFS, SL09=cycle.digest("another")))
    monkeypatch.setattr(cycle, "VERSION", "new")
    with pytest.raises(ValueError, match="CORRUPT"):
        run(root)


@pytest.mark.parametrize(
    "key", ["experiment_memory_store", "failure_memory_store", "reality_gap_store"]
)
def test_no_external_store(root, key):
    s = sample()
    with pytest.raises(ValueError, match="STORE"):
        run(root, replace(s, request=replace(s.request, **{key: object()})))


def test_mismatched_pin(root):
    with pytest.raises(ValueError, match="SEAL"):
        cycle.replay(root, [sample()], PROOFS, trusted="wrong", now_ns=NOW, slot_start_ns=NOW)


@pytest.mark.parametrize(
    "change",
    [
        dict(known_ns=NOW),
        dict(known_ns=True),
        dict(frozen_ns=NOW - 2),
        dict(currency="OTHER"),
        dict(net="NaN"),
        dict(estimate="Infinity"),
        dict(original=""),
    ],
)
def test_bad_row(root, change):
    s = sample()
    with pytest.raises(ValueError):
        run(root, replace(s, forecasts=(dict(s.forecasts[0], **change),)))


def test_no_double_count(root):
    s = sample()
    for duplicate in [s, replace(s, session="b"), replace(sample("c"), forecasts=s.forecasts)]:
        with pytest.raises(ValueError, match="DUPLICATE"):
            run(root, s, duplicate)


def test_dataset_time_and_location(root, tmp_path):
    s = sample()
    for other in [
        replace(s, dataset="wrong"),
        replace(s, closed_ns=NOW + 1),
        replace(s, due_ns=NOW - 1),
    ]:
        with pytest.raises(ValueError):
            run(root, other)
    with pytest.raises(ValueError, match="ROOT"):
        run(tmp_path)
    assert not list(tmp_path.iterdir())


def test_bad_journal_is_preserved(root, tmp_path):
    run(root)
    path = root / "journal"
    path.write_bytes(b"broken")
    with pytest.raises(ValueError):
        run(root)
    assert path.read_bytes() == b"broken"
    path.unlink()
    victim = tmp_path / "other"
    victim.write_bytes(b"untouched")
    path.symlink_to(victim)
    with pytest.raises(OSError):
        run(root)
    assert victim.read_bytes() == b"untouched"


def test_archive_cannot_trigger_research():
    body = dict(
        schema="double_play_feedback.v1",
        scope="OFFLINE_READBACK_ONLY",
        authority="NONE",
        training_allowed=False,
        productive_apply_authorized=False,
        independent_improvement=None,
        archive_cutoff=1,
        sessions=[dict(pending="APPROVED")],
    )
    with pytest.raises(ValueError, match="SESSION"):
        preflight(body, cycle.digest(body))
    body["training_allowed"] = True
    with pytest.raises(ValueError, match="SCOPE"):
        preflight(body, cycle.digest(body))


def test_failed_attempt_retained_once_without_promotion(root):
    s = sample()
    gap = fixture._dimension(observed=0.05, threshold=0.001)
    s = replace(s, request=replace(s.request, gap_dimensions=(gap,)))
    first = run(root, s)
    after = run(root, s, now=NOW + 1, start=NOW + 1)
    assert after["ack"] == first["ack"] and after["new"] == 0
    loop = after["development"][0]["loop"]
    assert loop["overall_status"] == cycle.owner.LOOP_FAILED
    assert "REJECTED_REALITY_GAP" in {r["failure_class"] for r in loop["failure_records"]}
    assert loop["promotion_authority"] == "NONE"


# Blueprint 1516–1528 and 2684–2694. Token use is separate from creation.
@pytest.mark.parametrize(
    ("field", "claim"),
    [
        ("research_loop_can_write_live_config", True),
        ("research_loop_can_increase_risk", True),
        ("research_loop_can_increase_leverage", True),
        ("research_loop_can_fund", True),
        ("research_loop_can_submit_order", True),
        ("research_loop_can_arm", True),
        ("research_loop_can_enable", True),
        ("research_loop_can_create_confirm_token", True),
        ("research_loop_can_use_confirm_token", True),
        ("research_loop_can_authorize_canary", True),
        ("research_loop_can_promote_to_live", True),
        ("self_learning_self_authorizing_separation", False),
        ("promotion_authority", "AUTHORIZED"),
    ],
)
def test_learning_claim_rejected_before_publication_and_on_restart(root, monkeypatch, field, claim):
    journal = root / "journal"
    owner = cycle.owner
    source = sample()
    clean = owner.run_canonical_automated_offline_research_loop_v1(source.request)
    owner.validate_canonical_automated_offline_research_loop_v1(clean)
    assert clean[field] != claim
    error = owner.AutomatedOfflineResearchLoopValidationError
    with monkeypatch.context() as patch:
        patch.setattr(
            owner,
            "run_canonical_automated_offline_research_loop_v1",
            lambda request: {**clean, field: claim},
        )
        with pytest.raises(error, match=field):
            run(root, source)
        body = json.loads(journal.read_bytes())["body"]
        assert body["records"] == [] and body["ack"] is None

    # A legitimate retry works. Recompute the outer receipt so rejection
    # must come from the semantic check, not a stale journal checksum.
    assert run(root, source)["new"] == 1
    original = journal.read_bytes()
    body = json.loads(original)["body"]
    body["records"][0]["loop"][field] = claim
    body["ack"] = cycle._ack(body["records"])
    changed = cycle._encode(cycle.sealed(body))
    journal.write_bytes(changed)
    for _ in range(2):
        with pytest.raises(error, match=field):
            run(root, source, now=NOW + DAY, start=NOW + DAY)
        assert journal.read_bytes() == changed

    journal.write_bytes(original)
    recovered = run(root, source, now=NOW + DAY, start=NOW + DAY)
    assert recovered["new"] == 0 and len(recovered["development"]) == 1
    assert recovered["authority"] == "NONE" and recovered["training_allowed"] is False
