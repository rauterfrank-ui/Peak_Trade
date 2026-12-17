"""I10 regression cases. The archive is verified separately using original evidence."""

import json
import shutil
from copy import deepcopy
from decimal import Decimal as D
from pathlib import Path

import pytest

from scripts.ops import prepare_double_play_robustness_review_v1 as cli
from src.experiments import double_play_robustness_review_v1 as x
from src.research import cross_sectional_path_efficiency_continuation_research_program_v1 as program
from src.research import (
    cross_sectional_short_horizon_return_reversal_hypothesis_backlog_v1 as sibling,
)
from tests.ops.test_double_play_paths_v1 import account, point
from tests.ops.test_double_play_robustness_v1 import paired


def regime(counts):
    return x.owner.sl04._eval_regime_stress(
        dict(regimes={k: dict(sample_size=n) for k, n in counts.items()}),
        x.owner.sl04.canonical_robustness_policy_v1(),
    )


def test_each_group_and_equal_boundary():
    counts = dict(bear=63, bull=72, FLAT=3896)
    result = x.shares(counts, regime(counts))
    assert result["breached"] == ["bear", "bull"]
    assert result["denominator"] == 4031
    assert result["groups"]["bear"]["share"] == 63 / 4031
    balanced = dict(bull=15, bear=85)
    assert x.shares(balanced, regime(balanced))["breached"] == []
    with pytest.raises(ValueError):
        x.shares(dict(bull=14, bear=86), regime(balanced))
    with pytest.raises(ValueError):
        x.shares(dict(bull=True), regime(balanced))


@pytest.mark.parametrize("incomplete", [False, True])
@pytest.mark.parametrize(
    "attack", ["rank", "swap", "scores", "identity", "mechanism", "authority", "costs"]
)
def test_never_rank_even_when_compatible(attack, incomplete):
    args = paired(incomplete)
    comp = x.owner.compare(*args)
    left = comp["sl05"]["left_experiment_id"]
    right = comp["sl05"]["right_experiment_id"]
    proof = dict(comparison=comp, arms=args[0])
    match = dict(
        champion=left,
        challenger=right,
        pair=deepcopy(comp["sl05"]),
        ranking=None,
        scores=None,
        swapped=False,
        status="INSUFFICIENT_EVIDENCE" if not incomplete else "REJECTED_COMPARABILITY",
        exclusions=comp["reasons"],
    )
    review = dict(
        match=match,
        productive_apply_authorized=False,
        judgements=dict(mechanism=dict(economic_status="BLOCKED")),
    )
    assert x.no_rank(proof, review)["ranking"] is None
    if attack == "rank":
        comp["ranking"] = [right]
    elif attack == "swap":
        match["swapped"] = True
    elif attack == "scores":
        match["scores"] = [10]
    elif attack == "identity":
        match.update(champion=right, challenger=left)
    elif attack == "mechanism":
        review["judgements"]["mechanism"]["economic_status"] = "PASS"
    elif attack == "authority":
        review["productive_apply_authorized"] = True
    elif attack == "costs":
        comp["sl05"]["comparison_identity"] = "0" * 64
    with pytest.raises(ValueError):
        x.no_rank(proof, review)


@pytest.mark.parametrize("mode", ["PAPER", "SHADOW"])
@pytest.mark.parametrize("stop", ["KILLED", "RECOVERING"])
@pytest.mark.parametrize("side", [-1, 1])
def test_stop_blocks_entry_but_does_not_consume_exit(tmp_path, mode, stop, side):
    prior = tmp_path / "prior.json"
    stopped = tmp_path / "stop.json"
    prior.write_text(json.dumps(dict(state="ACTIVE")))
    stopped.write_text(json.dumps(dict(state=stop)))
    ctx = dict(
        contract=account()[0].contract,
        binding=dict(native="FUT"),
        initial="100",
        points=[point(10, 100, old=side), point(20, 101, old=side, target=-side, switch=True)],
    )
    r = x.probe(ctx, mode, stopped, prior)
    assert r["prior_gate"]["block"] is False
    assert all(r[k]["block"] for k in ("entry", "reversal", "reentry"))
    assert r["exit"]["reduce"] and r["reduce_fill"]["reduce_only"]
    assert D(r["held"]["position"]) == side
    assert r["after"]["fills"] == 2 and D(r["after"]["free"]) == D(r["after"]["equity"])
    assert r["actual_slot_effect"] is r["damage"] is None
    assert r["cancellation"] == "NO_PENDING_ORDER"
    with pytest.raises(ValueError, match="ENTRY"):
        x.probe(ctx, mode, prior, prior)


@pytest.mark.parametrize("raw", [None, "broken", '{"state":"other"}'])
def test_missing_state_does_not_count_as_permission_or_hazard(tmp_path, raw):
    f = tmp_path / "state"
    if raw is not None:
        f.write_text(raw)
    with pytest.raises(ValueError, match="FILEGATE"):
        x.boundary(f, "exit", positioned=True)


def test_one_control_receipt_per_source_no_label():
    r = dict(session="s", cases=[dict(key="1", decision="A")])
    event = dict(session="t", status="PRESTART_ABORT")
    saved = x.learning_receipts([r], [event])
    assert x.learning_receipts([r, r], [event, event]) == saved
    assert len(saved["body"]) == 2
    assert all(
        not e["body"]["trainable"] and e["body"]["quality"] == "UNRESOLVED"
        for e in saved["body"].values()
    )
    with pytest.raises(ValueError, match="CONFLICT"):
        x.learning_receipts([r, dict(r, cases=[dict(key="1", decision="B")])], [event])


@pytest.mark.parametrize(
    "key,value",
    [
        ("status", "OPEN_BACKLOG"),
        ("retry_allowed", True),
        ("development_run_count", 0),
        ("evaluation_authorized", True),
    ],
)
def test_closed_neighbor_cannot_be_reopened(tmp_path, key, value):
    root = Path(__file__).resolve().parents[2]
    import src.research.cross_sectional_short_horizon_return_reversal_research_program_v1 as owner

    for name in (
        owner.PROGRAM_REL_PATH,
        owner.CLOSED_VOL,
        owner.CLOSED_CS_MOM,
        owner.GOVERNANCE_REL_PATH,
        sibling.BACKLOG_REL_PATH,
        sibling.GOVERNANCE_REL_PATH,
        sibling.REQUIRED_EVIDENCE + "summary.json",
    ):
        dest = tmp_path / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / name, dest)
    program.validate_closed_sibling(tmp_path)
    path = tmp_path / sibling.BACKLOG_REL_PATH
    path.write_text(json.dumps(dict(json.loads(path.read_bytes()), **{key: value})))
    with pytest.raises(sibling.BacklogValidationError):
        program.validate_closed_sibling(tmp_path)


def test_missing_july_evidence_does_not_inherit_registration_pass(tmp_path, monkeypatch):
    # No substitute manifest or ledger. Simulate an empty external root only.
    for field in (
        "CANONICAL_EVALUATION_DIR",
        "SOURCE_CLASSIFICATION_EVIDENCE_DIR",
        "PRE_REPAIR_CLASSIFICATION_EVIDENCE_DIR",
        "PR5086_CLOSEOUT_DIR",
        "DISCOVERY_EVIDENCE_DIR",
    ):
        monkeypatch.setattr(cli.ehlers, field, tmp_path / field)
    monkeypatch.setattr(cli.ehlers, "DURABLE_ARCHIVE_ROOT", tmp_path)
    report = cli.original_ehlers()
    assert report["status"] == "MISSING_ORIGINAL" and len(report["missing"]) == 11
    assert not report["retry"] and not report["accounting_verified"]
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "answer,danger,label",
    [
        ("STOP", True, "JUSTIFIED_STOP"),
        ("STOP", False, "FALSE_ALARM"),
        ("ALLOW", True, "MISSED_DANGER"),
        ("ALLOW", False, "CORRECT_RELEASE"),
    ],
)
def test_time_bound_independent_classification_is_never_an_execution(answer, danger, label):
    event = dict(key="k", at="1970-01-01T00:00:01.000001+00:00", protection=dict(key="k"))
    session = dict(session="s", cases=[event])
    packet = x.sealed(
        dict(
            scope="ARCHIVE_DIAGNOSTIC",
            authority="NONE",
            training_allowed=False,
            productive_apply_authorized=False,
            sessions=[session],
            shadow_history=[],
            learning_a=x.learning_receipts([session], []),
        )
    )
    (receipt,) = x.read_learning(packet, packet["sha256"]).values()
    start = dict(key="k", known=1000001, expires=1000002)
    reply = dict(start, source="gate", active=answer == "STOP", answer=answer)
    ref = dict(start, source="observer", independent=True, danger=danger)

    def assess(reference):
        return x.assess_protection(
            receipt,
            receipt["sha256"],
            response=reply,
            response_pin=x.digest(reply),
            reference=reference,
            reference_pin=x.digest(reference),
        )

    v = assess(ref)
    assert v["quality"] == label and v["blocked_action"] is v["damage"] is None
    assert assess(None)["quality"] == "UNRESOLVED"
    for bad in (
        dict(ref, known=1000002),
        dict(ref, expires=1000000),
        dict(ref, source="gate"),
        dict(ref, key="other"),
    ):
        with pytest.raises(ValueError):
            assess(bad)
    wrong = x.sealed(dict(packet["body"], learning_a=x.sealed({})))
    with pytest.raises(ValueError, match="RECEIPTS"):
        x.read_learning(wrong, wrong["sha256"])
    with pytest.raises(ValueError, match="SEAL"):
        x.read_learning(wrong, packet["sha256"])
