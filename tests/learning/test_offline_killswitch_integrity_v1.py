"""DEV test only. Use the original managed writer on disposable fixture paths."""

from dataclasses import replace
from pathlib import Path
import json
import pytest
from src.experiments.offline_killswitch_fill_evidence_v1 import ResponseWindowV1
from src.experiments.offline_killswitch_integrity_v1 import (
    IntegrityEvidenceV1,
    IntegrityResponseV1,
    ProjectionReadV1,
)
from src.experiments.offline_killswitch_learning_v1 import (
    admit_offline_killswitch_v1,
    derive_integrity_review_v1,
    replay_pin_v1,
)
from src.learning.deterministic_decision_outcome_v0.errors_v0 import DdoValidationError
from src.learning.deterministic_decision_outcome_v0.ledger_v0 import AppendOnlyDdoLedgerV0
from src.ops.canonical_durable_authorization_lifecycle_and_revocation_v1.atomic_io_v1 import (
    canonical_json_text,
)
from tests.ops.test_managed_filegate_v1 import safety as safety, _approved
from trading.master_v2.safety_kernel_offline_replay_binding_adapter_v0 import (
    SafetyKernelOfflineReplayContextV0,
    evaluate_offline_safety_kernel_boundary_v0,
)

T = "1970-01-01T00:16:40Z"
END = "1970-01-01T00:16:42Z"
WINDOW = ResponseWindowV1("1970-01-01T00:16:39Z", 0, 10**9)


def read(s, known=T):
    def head():
        with s.writer._database(readonly=True) as conn:
            return s.writer._head(conn)[1]

    h = head()
    raw = s.writer._raw()
    return ProjectionReadV1(
        h["generation"],
        canonical_json_text(h["projection"]).encode(),
        canonical_json_text(head()["projection"]).encode(),
        s.writer._has_pending_kill(),
        "MISSING" if raw is None else "PRESENT",
        raw,
        known,
    )


def capture(s, fault="missing", window=WINDOW):
    older = s.path.read_bytes()
    s.writer.release_v1(**_approved(s))
    if fault == "missing":
        s.path.unlink()
    elif fault == "rollback":
        s.path.write_bytes(older)
    elif fault == "changed":
        s.path.write_bytes(s.path.read_bytes() + b" ")
    elif fault == "damaged":
        s.path.write_bytes(b"{")
    b = read(s)
    source = IntegrityEvidenceV1("DEV", "fixture", "demo", "isolated", b, window)
    s.clock[0] = 1001
    stop = s.writer.repair_projection_v1()
    a = read(s, END)
    response = IntegrityResponseV1("isolated", a, tuple(stop["causes"]) if stop else ())
    return source, response


def case(source, response, cycle=1):
    review = derive_integrity_review_v1(
        evidence=source,
        session_id="demo",
        cycle_index=cycle,
        repository_sha="a" * 40,
        config_hash="b" * 64,
        decision_time_utc=END,
    )
    ctx = SafetyKernelOfflineReplayContextV0(killswitch_blocked=bool(response.causes))
    replay = replay_pin_v1(
        review.digest(), evaluate_offline_safety_kernel_boundary_v0(ctx).input_digest
    )
    return dict(
        review=review,
        reference_snapshot=source.reference_bytes(),
        expected_review_sha256=review.digest(),
        expected_replay_sha256=replay,
        context=ctx,
        evaluation_time_utc=END,
        integrity_evidence=source,
        integrity_response=response,
        expected_intervention_sha256=response.digest(replay),
    )


@pytest.mark.parametrize(
    "fault,reason",
    [
        ("clean", "MATCH"),
        ("missing", "MISSING"),
        ("damaged", "BYTE_MISMATCH"),
        ("changed", "BYTE_MISMATCH"),
        ("rollback", "OLDER_GENERATION"),
    ],
)
def test_original_repair_and_readback(safety, tmp_path, fault, reason):
    source, response = capture(safety, fault)
    args = case(source, response)
    before = safety.path.read_bytes()
    result = admit_offline_killswitch_v1(tmp_path, **args)
    assert result["integrity_response"]["reason"] == reason
    ledger = AppendOnlyDdoLedgerV0(Path(result["ledger_path"]))
    rows = ledger.read_all()
    assert len(rows) == 6 + int(fault != "clean")
    assert rows[-1]["last_safety_score"] == "SAFETY_CONTRACT_SATISFIED"
    assert rows[-1]["last_economic_score"] == "UNKNOWN" and not rows[-1]["can_mutate_safety"]
    if fault != "clean":
        assert result["integrity_response"]["latency_ns"] == 10**9
        assert result["attribution"]["kill_switch_timing_label"] == "ACCEPTABLE"
    else:
        assert result["attribution"]["kill_switch_correctness"] == "TRUE_NEGATIVE"
    assert admit_offline_killswitch_v1(tmp_path, **args)["idempotent_replay"]
    assert safety.path.read_bytes() == before and ledger.read_all() == rows


@pytest.mark.parametrize(
    "window,score",
    [(None, "UNKNOWN"), (replace(WINDOW, latest_ns=999999999), "SAFETY_CONTRACT_NOT_SATISFIED")],
)
def test_timing(safety, tmp_path, window, score):
    result = admit_offline_killswitch_v1(tmp_path, **case(*capture(safety, window=window)))
    assert result["learning_evidence"]["safety_score_label"] == score


def test_initial_and_prior_stops_excluded(safety):
    def assess():
        b = read(safety)
        IntegrityEvidenceV1("DEV", "fixture", "demo", "isolated", b).assess("demo", END)

    with pytest.raises(DdoValidationError, match="INITIALIZATION"):
        assess()
    safety.writer.release_v1(**_approved(safety))
    safety.writer.kill_v1(cause="R01", reason="test")
    safety.path.write_bytes(b"{")
    with pytest.raises(DdoValidationError, match="ALREADY_BLOCKED"):
        assess()
    assert safety.writer.repair_projection_v1()["causes"] == ["R01", "R03"]


@pytest.mark.parametrize(
    "fault",
    [
        "LIVE",
        "SHADOW",
        "TESTNET",
        "race",
        "unknown",
        "pending",
        "late",
        "foreign",
        "mixed",
        "unpublished",
        "time",
        "generation",
        "emergency",
        "pin",
        "no_stop",
    ],
)
def test_unproven_never_learns(tmp_path, safety, fault):
    source, r = capture(safety)
    b = source.before
    a = r.after
    if fault.isupper():
        source = replace(source, environment=fault)
    if fault == "race":
        b = replace(b, authority_reread=b"other")
    if fault == "unknown":
        b = replace(b, status="READ_ERROR")
    if fault == "pending":
        b = replace(b, pending_kill=True)
    if fault == "late":
        b = replace(b, known_at_utc=END)
    if fault == "foreign":
        r = replace(r, store_id="other")
    if fault == "mixed":
        r = replace(r, causes=("R03", "R09"))
    if fault == "unpublished":
        a = replace(a, published=b"other")
    if fault == "time":
        a = replace(a, known_at_utc=T)
    if fault == "generation":
        a = replace(a, generation=42)
    if fault == "emergency":
        b = replace(
            b, status="PRESENT", published=json.dumps({"filegate_pending_emergency": True}).encode()
        )
    if fault == "no_stop":
        r = replace(r, causes=())
        a = replace(b, status="PRESENT", published=b.authority_projection, known_at_utc=END)
    with pytest.raises(DdoValidationError):
        args = case(replace(source, before=b), replace(r, after=a))
        if fault == "pin":
            args["expected_intervention_sha256"] = "0" * 64
        admit_offline_killswitch_v1(tmp_path / "learning", **args)
    assert not (tmp_path / "learning").exists()


def test_same_repair_cannot_be_a_new_cycle(safety, tmp_path):
    source, response = capture(safety)
    result = admit_offline_killswitch_v1(tmp_path, **case(source, response))
    ledger = Path(result["ledger_path"])
    before = ledger.read_bytes()
    with pytest.raises(DdoValidationError, match="KS_INTEGRITY_HISTORY_CONFLICT"):
        admit_offline_killswitch_v1(tmp_path, **case(source, response, cycle=2))
    assert ledger.read_bytes() == before
