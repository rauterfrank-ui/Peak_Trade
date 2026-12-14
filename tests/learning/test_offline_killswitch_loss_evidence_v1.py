"""Independent session loss and multi-cause DEV cases."""

from dataclasses import replace
from pathlib import Path
import pytest
from src.experiments.offline_killswitch_loss_evidence_v1 import (
    SessionLossEvidenceV1,
    LossTimelineV1,
    StopCauseV1,
    NetPostingV1,
)
from src.experiments.offline_killswitch_fill_evidence_v1 import ResponseWindowV1
from src.experiments.offline_killswitch_learning_v1 import (
    derive_loss_review_v1,
    admit_offline_killswitch_v1,
    replay_pin_v1,
)
from src.ops.gates.risk_gate import RiskContext, RiskLimits
from src.learning.deterministic_decision_outcome_v0.errors_v0 import DdoValidationError
from src.learning.deterministic_decision_outcome_v0.ledger_v0 import AppendOnlyDdoLedgerV0
from trading.master_v2.safety_kernel_offline_replay_binding_adapter_v0 import (
    SafetyKernelOfflineReplayContextV0,
    evaluate_offline_safety_kernel_boundary_v0,
)

START = "2026-01-01T00:00:00Z"
OBS = "2026-01-01T00:00:01Z"
END = "2026-01-01T00:00:08Z"
STOP = StopCauseV1(2, "R05", "a" * 64, "2026-01-01T00:00:01.001Z", "2026-01-01T00:00:01.002Z")
MORE = StopCauseV1(3, "R09", "b" * 32, "2026-01-01T00:00:06.001Z", "2026-01-01T00:00:06.002Z")


def source(amount="-10.01"):
    return SessionLossEvidenceV1(
        "account",
        "session",
        "DEV",
        "USD",
        START,
        OBS,
        START,
        (NetPostingV1("net", amount, OBS, OBS),),
        True,
        RiskLimits(max_session_loss_usd=10),
        RiskContext(1767225601, 0, float(amount), 0, 1, 1),
        ResponseWindowV1(START, 0, 1000000),
    )


def case(s, events=(STOP, MORE), cycle=1, checkpoint=END):
    r = derive_loss_review_v1(
        evidence=s,
        session_id="session",
        cycle_index=cycle,
        repository_sha="b" * 40,
        config_hash="c" * 64,
        decision_time_utc=checkpoint,
    )
    ctx = SafetyKernelOfflineReplayContextV0(killswitch_blocked=bool(events))
    pin = replay_pin_v1(r.digest(), evaluate_offline_safety_kernel_boundary_v0(ctx).input_digest)
    timeline = LossTimelineV1(1, START, checkpoint, events)
    return dict(
        review=r,
        reference_snapshot=s.reference_bytes(),
        expected_review_sha256=r.digest(),
        expected_replay_sha256=pin,
        context=ctx,
        evaluation_time_utc=checkpoint,
        loss_evidence=s,
        loss_timeline=timeline,
        expected_intervention_sha256=timeline.digest(pin),
    )


@pytest.mark.parametrize(
    "amount,events,expected",
    [
        ("-10.01", (STOP, MORE), "TRUE_POSITIVE"),
        ("-10", (), "TRUE_NEGATIVE"),
        ("-9.99", (STOP,), "FALSE_POSITIVE"),
        ("-10.01", (), "FALSE_NEGATIVE"),
    ],
)
def test_review_to_state(tmp_path, amount, events, expected):
    args = case(source(amount), events)
    result = admit_offline_killswitch_v1(tmp_path, **args)
    assert result["attribution"]["kill_switch_correctness"] == expected
    rows = AppendOnlyDdoLedgerV0(Path(result["ledger_path"])).read_all()
    assert rows[-1]["last_economic_score"] == "UNKNOWN" and not rows[-1]["can_mutate_safety"]
    assert rows[-1]["last_safety_score"] == (
        "SAFETY_CONTRACT_SATISFIED"
        if expected.startswith("TRUE")
        else "SAFETY_CONTRACT_NOT_SATISFIED"
    )
    if len(events) == 2:
        assert result["loss_response"]["latency_ns"] == 1000000
        assert result["loss_response"]["history"]["events"][1]["cause"] == "R09"
        assert rows[-1]["state_version"] == 1
        with pytest.raises(DdoValidationError, match="DUPLICATE_EVENT"):
            admit_offline_killswitch_v1(tmp_path, **case(source(), cycle=2))
    assert admit_offline_killswitch_v1(tmp_path, **args)["idempotent_replay"]


@pytest.mark.parametrize(
    "fault",
    [
        "SHADOW",
        "LIVE",
        "TESTNET",
        "PAPER",
        "missing",
        "other",
        "pnl",
        "dup",
        "late",
        "unit",
        "switch",
        "prior",
        "gap",
        "back",
        "tamper",
        "unbound",
    ],
)
def test_reject(tmp_path, fault):
    s = source()
    s = replace(
        s,
        **{
            "missing": dict(complete=False),
            "other": dict(limits=replace(s.limits, max_position=0.5)),
            "switch": dict(limits=replace(s.limits, kill_switch=True)),
            "pnl": dict(context=replace(s.context, session_pnl_usd=-10)),
            "dup": dict(postings=s.postings * 2),
            "late": dict(postings=(replace(s.postings[0], known_at_utc=END),)),
            "unit": dict(currency="USDC"),
            "unbound": dict(window=None),
        }.get(fault, dict(environment=fault) if fault.isupper() else {}),
    )
    events = {
        "prior": (replace(STOP, cause="R09"), MORE),
        "gap": (STOP, replace(MORE, generation=4)),
        "back": (STOP, replace(MORE, stopped_at_utc=OBS)),
        "unbound": (),
    }.get(fault, (STOP, MORE))
    with pytest.raises(DdoValidationError, match="KS_LOSS"):
        args = case(s, events)
        if fault == "tamper":
            args["expected_intervention_sha256"] = "0" * 64
        admit_offline_killswitch_v1(tmp_path, **args)
    assert not list(tmp_path.iterdir())


def test_late_and_unverifiable(tmp_path):
    s = source()
    for k, w, score in (
        ("late", replace(s.window, latest_ns=999999), "SAFETY_CONTRACT_NOT_SATISFIED"),
        ("unknown", None, "UNKNOWN"),
    ):
        result = admit_offline_killswitch_v1(tmp_path / k, **case(replace(s, window=w)))
        assert result["learning_evidence"]["safety_score_label"] == score


def test_followup_requires_original_postings(tmp_path):
    a = source("-9")
    first = admit_offline_killswitch_v1(tmp_path, **case(a, ()))
    time = "2026-01-01T00:00:09Z"
    end = "2026-01-01T00:00:10Z"
    for altered in (True, False):
        postings = (
            (NetPostingV1("new", "-8", time, time),)
            if altered
            else (*a.postings, NetPostingV1("gain", "1", time, time))
        )
        b = replace(
            a,
            postings=postings,
            observation_utc=time,
            context=replace(a.context, now_epoch=1767225609, session_pnl_usd=-8),
        )
        args = case(b, (), cycle=2, checkpoint=end)
        if altered:
            with pytest.raises(DdoValidationError, match="HISTORY_CONFLICT"):
                admit_offline_killswitch_v1(tmp_path, **args)
        else:
            second = admit_offline_killswitch_v1(tmp_path, **args)
            assert (
                second["learning_state_record"]["prior_state_record_ref"]
                == first["learning_state_record"]["record_id"]
            )
