"""Cross-revision recovery never writes to the original Paper ledger or grants training."""

from types import SimpleNamespace
import pytest

from scripts.ops import recover_scheduled_paper5_research_v1 as replay
from tests.ops.test_admit_scheduled_learning_v1 import RUN, case as case
from tests.ops.test_scheduled_learning_research_v1 import prepare
from src.experiments.canonical_experiment_identity_v1 import CanonicalCodeProvenanceV1

CODE = CanonicalCodeProvenanceV1("f" * 40, "CLEAN")


def _pin(root):
    packet = replay._read(root / "admitted.json")
    b = packet["binding"]
    return dict(
        case=root.name,
        stage="PENDING",
        source=b["source_digest"],
        digest=packet["learning_evidence"]["content_hash"],
        original=replay._fingerprint(root),
    )


def test_native_recovery_and_retry(case, monkeypatch):
    row, root = prepare(5, monkeypatch)
    (item,) = row["episodes"]
    (root / "research").mkdir()
    store = case / "scheduled-paper5-recovery-v1"
    monkeypatch.setattr(replay, "STORE", store)
    monkeypatch.setattr(replay, "_checkpoint", lambda: None)
    dataset = replay.research._dataset
    market = dataset()[1]
    monkeypatch.setattr(replay.research.scheduled, "inspect_code_provenance_v1", lambda path: CODE)
    from src.experiments import scheduled_candidate_shadow_v1 as shadow

    monkeypatch.setattr(
        shadow, "finish_if_due", lambda *_: pytest.fail("historical candidate launched")
    )
    entry = _pin(root)
    config = replay.review._read(replay.ROOT / replay.CONFIG)
    market["pages"] = {}
    monkeypatch.setattr(
        replay.research,
        "_dataset",
        lambda *a, archived_only: (dataset()[0], market) if archived_only else pytest.fail(),
    )
    scope = dict(
        market_case=dict(case=root.name, market=replay.digest_v1(market)),
        window=replay.digest_v1({}),
        config=replay.digest_v1(config),
        processor_revision=CODE.git_sha,
    )
    dest = replay._destination(RUN)
    replay.publish_v1(dest / "scope.json", scope)

    def step():
        return replay._one(RUN, row, item, entry, scope, CODE)

    result = step()
    assert result["mechanism"] == "MECHANISM_PASS"
    assert result["evaluation"]["economic_status"] == "BLOCKED"
    assert result["authority"] == "NONE"
    work = dest / root.name / "research"
    job = replay._read(work / "jobs" / (entry["digest"] + ".json"))
    assert job["code_sha"] == CODE.git_sha and job["source"]["run"] == RUN.identity()
    assert not job["history"] and not replay._read(work / "core/forward.json")["previous"]
    from src.experiments import research_public_spread_return_v1 as public

    monkeypatch.setattr(public, "_fetch_quote", lambda *_: pytest.fail("reused quote window"))
    assert step() == result
    assert replay._fingerprint(root) == entry["original"]
    assert (
        replay.intake.gate._scheduled_case.get() is replay._scheduled_research_binding.get() is None
    )
    (root / "research/unexpected").write_text("new")
    with pytest.raises(ValueError, match="SOURCE_CHANGED"):
        step()
    assert replay.intake.gate._scheduled_case.get() is None


def test_reject_foreign_admission_and_incomplete_ledger(case, monkeypatch):
    row, root = prepare(5, monkeypatch)
    (item,) = row["episodes"]
    pin = root / "first-observed.json"
    changed = dict(replay._read(pin), slot=3)
    raw = pin.read_bytes()
    pin.unlink()
    replay.publish_v1(pin, changed)
    with pytest.raises(ValueError, match="BINDING_CHANGED"):
        with replay._original(RUN, row, item):
            pytest.fail()
    pin.write_bytes(raw)
    evidence = root / "ledger/paper-episodes" / item["episode"] / "result.json"
    evidence.unlink()
    with pytest.raises(ValueError, match="UNBOUND_SOURCE_FILE"):
        with replay._original(RUN, row, item):
            pytest.fail()
    assert not evidence.exists()


def test_no_market_fetch_or_repair(tmp_path):
    with pytest.raises(ValueError, match="ARCHIVE_REQUIRED"):
        replay.research._dataset(tmp_path, {"instId": "UNKNOWN"}, RUN, archived_only=True)
    assert not list(tmp_path.iterdir())


def test_legacy_partial_cannot_hide_started_job(tmp_path):
    work = tmp_path / "research"
    packet = dict(
        binding=dict(known_at="2026-01-01T00:00:00Z"), learning_evidence=dict(content_hash="a" * 64)
    )
    replay.publish_v1(work / "market/source.json", dict(known="2026-01-02T00:00:00Z"))
    replay.publish_v1(work / "plan-clock.json", [f"2026-01-02T00:01:{s:02d}Z" for s in range(11)])
    assert replay._legacy(tmp_path, packet, RUN.sha) == "PLANNED"
    (work / "jobs").mkdir()
    with pytest.raises(ValueError, match="UNBOUND_SOURCE_FILE"):
        replay._legacy(tmp_path, packet, RUN.sha)


def test_wrong_digest_dirty_source_and_early_data(case, monkeypatch):
    source = dict(known="2026-01-01T00:00:00Z")
    entry = dict(case="d" * 64, market=replay.digest_v1(source), known_at="2026-01-02T00:00:00Z")
    manifest = dict(source_revision=RUN.sha, cases=[entry], session=RUN.session(5))
    replay.publish_v1(
        replay.intake.STORE / RUN.session(5) / entry["case"] / "research/market/source.json", source
    )
    sha = replay.digest_v1(manifest)
    for code, expected in [
        (CODE, "1" * 64),
        (SimpleNamespace(working_tree_status="DIRTY"), sha),
        (CanonicalCodeProvenanceV1(RUN.sha, "CLEAN"), sha),
    ]:
        with pytest.raises(ValueError, match="PIN_MISMATCH"):
            replay._scope(manifest, code, expected)
    with pytest.raises(ValueError, match="NO_ELIGIBLE_WINDOW"):
        replay._scope(manifest, CODE, sha)
