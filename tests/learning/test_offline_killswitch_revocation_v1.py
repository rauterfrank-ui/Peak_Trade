"""Synthetic release, signed revocation and original risk readers on temporary paths."""

from dataclasses import replace
from pathlib import Path
import pytest
from src.experiments.offline_killswitch_revocation_v1 import (
    RevocationEvidenceV1,
    RevocationResponseV1,
)
from src.experiments.offline_killswitch_integrity_v1 import IntegrityEvidenceV1
from src.experiments.offline_killswitch_learning_v1 import admit_offline_killswitch_v1
from src.learning.deterministic_decision_outcome_v0.errors_v0 import DdoValidationError
from src.learning.deterministic_decision_outcome_v0.ledger_v0 import AppendOnlyDdoLedgerV0
from src.ops.filegate_recovery_authority_v1 import sign_filegate_revocation_v1
from src.ops.full_core_live_path_composition_root_v1.durable_filegate_join_v1 import (
    read_durable_filegate_join_evidence_v1 as joined,
)
from tests.ops.test_managed_filegate_v1 import safety as safety, _approved
from tests.learning.test_offline_killswitch_integrity_v1 import read, case, T, END, WINDOW


def capture(s):
    approval = _approved(s)
    s.writer.release_v1(**approval)
    active = IntegrityEvidenceV1(
        "DEV", "fixture", "demo", str(s.path), read(s), replace(WINDOW, latest_ns=2 * 10**9)
    )
    envelope = sign_filegate_revocation_v1(release=approval["release"], issuer_key=s.issuer_key)
    with s.writer._database(readonly=True) as db:
        issuer = s.writer._head(db)[0]["issuer"]
    source = RevocationEvidenceV1(active, issuer, envelope, T, joined())
    s.clock[0] = 1001
    s.writer.revoke_release_v1(revocation=envelope)
    s.writer.revoke_release_v1(revocation=envelope)
    with s.writer._database(readonly=True) as db:
        [(target,)] = db.execute("SELECT id FROM events WHERE kind='REVOKED'").fetchall()
    return source, RevocationResponseV1(
        read(s, "1970-01-01T00:16:41Z"),
        tuple(s.writer.inspect_stop_v1()["causes"]),
        target,
        joined(),
        END,
    )


@pytest.mark.parametrize(
    "bounds,label,score",
    [
        ((0, 2000000000), "ACCEPTABLE", "SAFETY_CONTRACT_SATISFIED"),
        ((0, 999999999), "TOO_LATE", "SAFETY_CONTRACT_NOT_SATISFIED"),
        ((0, 1000000000), "UNKNOWN", "UNKNOWN"),
        ((2000000001, 3000000000), "TOO_EARLY", "SAFETY_CONTRACT_NOT_SATISFIED"),
        (None, "UNKNOWN", "UNKNOWN"),
    ],
)
def test_reader_window(safety, tmp_path, bounds, label, score):
    s, r = capture(safety)
    w = replace(WINDOW, earliest_ns=bounds[0], latest_ns=bounds[1]) if bounds else None
    s = replace(s, active=replace(s.active, window=w))
    args = case(s, r)
    out = admit_offline_killswitch_v1(tmp_path, **args)
    m = out["revocation_response"]
    assert m["trigger_latency_ns"] == 10**9 and m["veto_upper_bound_ns"] == 2 * 10**9
    assert out["attribution"]["kill_switch_timing_label"] == label
    if label == "TOO_LATE":
        assert out["attribution"]["kill_switch_correctness"] == "FALSE_NEGATIVE"
    ledger = AppendOnlyDdoLedgerV0(Path(out["ledger_path"]))
    rows = ledger.read_all()
    assert rows[-1]["last_safety_score"] == score and not rows[-1]["can_mutate_safety"]
    assert admit_offline_killswitch_v1(tmp_path, **args)["idempotent_replay"]
    with pytest.raises(DdoValidationError):
        admit_offline_killswitch_v1(tmp_path, **case(s, r, 2))
    assert ledger.read_all() == rows


@pytest.mark.parametrize(
    "fault",
    [
        "signature",
        "target",
        "other",
        "prior",
        "reader",
        "path",
        "overlay",
        "cause",
        "time",
        "receipt",
        "pin",
        "scope",
        "generation",
        "publish",
        "context",
    ],
)
def test_conflicts(safety, tmp_path, fault):
    s, r = capture(safety)
    if fault == "signature":
        s = replace(s, issuer_hex="0" * 64)
    if fault == "target":
        s = replace(
            s, revocation=sign_filegate_revocation_v1(release={}, issuer_key=safety.issuer_key)
        )
    if fault == "other":
        r = replace(r, revoked_sha256="0" * 64)
    if fault == "prior":
        s = replace(s, prior_reader=r.reader)
    if fault == "reader":
        r = replace(r, reader=replace(r.reader, boolean_reader_blocked=False))
    if fault == "path":
        r = replace(r, reader=replace(r.reader, state_path="other"))
    if fault == "overlay":
        r = replace(r, reader=replace(r.reader, env_overlay_used_as_durable_evidence=True))
    if fault == "cause":
        r = replace(r, causes=("R06", "R09"))
    if fault == "time":
        r = replace(r, observed_utc=T)
    if fault == "receipt":
        s = replace(s, received_utc=END)
    if fault == "scope":
        s = replace(s, active=replace(s.active, environment="SHADOW"))
    if fault == "generation":
        r = replace(r, after=replace(r.after, generation=77))
    if fault == "publish":
        r = replace(r, after=replace(r.after, published=None))
    with pytest.raises(DdoValidationError):
        args = case(s, r)
        if fault == "pin":
            args["expected_intervention_sha256"] = "0" * 64
        if fault == "context":
            args["context"] = replace(args["context"], killswitch_blocked=False)
        admit_offline_killswitch_v1(tmp_path, **args)
    assert not list(tmp_path.rglob("observations.jsonl"))
