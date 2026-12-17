"""The three operator artifacts are one research proposal, never a partial update."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from src.governance.promotion_loop import PromotionProposal, materialize_promotion_proposals

ROOT = Path("reports/live_promotion")
NAMES = ["proposal_meta.json", "config_patches.json", "OPERATOR_CHECKLIST.md"]


@pytest.fixture(autouse=True)
def checkout(tmp_path, monkeypatch):
    root = tmp_path / "checkout"
    root.mkdir()
    monkeypatch.chdir(root)
    monkeypatch.setattr("src.meta.learning_loop.learning_output_v1._CHECKOUT", root)
    return root


def _proposal(key="trial", title="Trial"):
    return PromotionProposal(key, title, "Offline", [])


@pytest.mark.parametrize("kind", ["foreign", "cwd", "traversal", "absolute", "parent", "link"])
def test_foreign_proposal_targets_are_untouched(checkout, tmp_path, monkeypatch, kind):
    other = tmp_path / "outside"
    other.mkdir()
    proposal = _proposal()
    base = ROOT
    if kind == "foreign":
        base = other
    elif kind == "cwd":
        monkeypatch.chdir(other)
    elif kind == "traversal":
        proposal.proposal_id = "../../config"
    elif kind == "absolute":
        proposal.proposal_id = str(other)
    elif kind == "parent":
        ROOT.parent.symlink_to(other, target_is_directory=True)
    else:
        ROOT.mkdir(parents=True)
        (ROOT / "trial").symlink_to(other, target_is_directory=True)
    with pytest.raises(ValueError):
        materialize_promotion_proposals([proposal], base)
    assert not list(other.iterdir())
    assert not (checkout / "config").exists()
    assert proposal.output_dir is None


@pytest.mark.parametrize("name", NAMES)
def test_one_redirected_file_blocks_the_entire_proposal(tmp_path, name):
    marker = tmp_path / "foreign"
    marker.write_bytes(b"untouched")
    target = ROOT / "trial"
    target.mkdir(parents=True)
    (target / name).symlink_to(marker)
    with pytest.raises(ValueError):
        materialize_promotion_proposals([_proposal()], ROOT)
    assert marker.read_bytes() == b"untouched"
    assert list(target.iterdir()) == [target / name]


def test_retry_retains_files_and_conflicting_reuse_keeps_original():
    proposal = _proposal()
    paths = materialize_promotion_proposals([proposal], ROOT)
    assert paths == [ROOT / "trial" / name for name in NAMES]
    assert proposal.output_dir == ROOT / "trial"
    before = [(p.stat().st_ino, p.read_bytes()) for p in paths]
    assert materialize_promotion_proposals([_proposal()], ROOT) == paths
    with pytest.raises(ValueError):
        materialize_promotion_proposals([_proposal(title="Different")], ROOT)
    assert before == [(p.stat().st_ino, p.read_bytes()) for p in paths]
    assert list(ROOT.iterdir()) == [ROOT / "trial"]


def test_failed_render_leaves_no_visible_output():
    proposal = _proposal()
    proposal.meta["invalid"] = object()
    with pytest.raises(TypeError):
        materialize_promotion_proposals([proposal], ROOT)
    assert not (ROOT / "trial").exists()
    assert proposal.output_dir is None


def test_existing_empty_directory_is_not_replaced():
    target = ROOT / "trial"
    target.mkdir(parents=True)
    original = target.stat()
    with pytest.raises(ValueError):
        materialize_promotion_proposals([_proposal()], ROOT)
    assert target.stat().st_ino == original.st_ino
    assert not list(target.iterdir())
    assert list(ROOT.iterdir()) == [target]


def test_interrupted_second_file_cleans_only_own_staging_directory(monkeypatch):
    proposal = _proposal()
    original = os.fsync
    calls = 0

    def interrupt(fd):
        nonlocal calls
        calls += 1
        assert not (ROOT / "trial").exists()
        if calls == 2:
            raise OSError("test interruption")
        original(fd)

    monkeypatch.setattr(os, "fsync", interrupt)
    with pytest.raises(ValueError, match="test interruption"):
        materialize_promotion_proposals([proposal], ROOT)
    assert proposal.output_dir is None
    assert not list(ROOT.iterdir())


def test_concurrent_conflicts_cannot_mix_artifacts():
    def attempt(title):
        try:
            materialize_promotion_proposals([_proposal(title=title)], ROOT)
        except ValueError:
            return None
        return title

    with ThreadPoolExecutor(max_workers=2) as pool:
        winners = [t for t in pool.map(attempt, ["first", "second"]) if t]
    assert len(winners) == 1
    target = ROOT / "trial"
    assert json.loads((target / NAMES[0]).read_bytes())["title"] == winners[0]
    assert f"**Title:** {winners[0]}" in (target / NAMES[2]).read_text()
    assert list(ROOT.iterdir()) == [target]


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("redirect", [False, True])
def test_switch_collision_prevents_entire_proposal(checkout, monkeypatch, name, redirect):
    from src.governance.promotion_loop.proposal_output_v1 import publish_proposal

    state = ROOT / "trial" / name
    if redirect:
        link = checkout / "switch.json"
        link.symlink_to(state)
        state = link
    monkeypatch.setenv("PEAKTRADE_KILL_SWITCH_STATE_PATH", str(state))
    for _ in range(2):
        with pytest.raises(ValueError, match="kill-switch"):
            materialize_promotion_proposals([_proposal()], ROOT)
        with pytest.raises(ValueError, match="kill-switch"):
            publish_proposal(ROOT, "trial", metadata="{}", patches="[]", checklist="review")
        assert not ROOT.exists()
    materialize_promotion_proposals([_proposal("other")], ROOT)
    assert sorted(p.name for p in (ROOT / "other").iterdir()) == sorted(NAMES)


@pytest.mark.parametrize(
    "change",
    ["pending", "policy", "sanity", "retired", "rejected", "ineligible", "flag", "leverage"],
)
def test_mixed_proposal_cannot_count_a_refusal_as_accepted(change):
    from src.governance.promotion_loop import (
        DecisionStatus,
        PromotionCandidate,
        build_promotion_proposals,
        filter_candidates_for_live,
    )
    from src.meta.learning_loop.models import ConfigPatch, PatchStatus

    candidates = [
        PromotionCandidate(
            ConfigPatch(key, "research.window", 1, 2, status=PatchStatus.APPLIED_OFFLINE),
            eligible_for_live=True,
        )
        for key in ("first", "second")
    ]
    decisions = filter_candidates_for_live(candidates)
    proposal = build_promotion_proposals(decisions)[0]
    second = decisions[1]
    if change == "pending":
        second.status = DecisionStatus.PENDING
    elif change == "policy":
        second.status = DecisionStatus.REJECTED_BY_POLICY
    elif change == "sanity":
        second.status = DecisionStatus.REJECTED_BY_SANITY_CHECK
    elif change in ("retired", "rejected"):
        second.candidate.patch.status = PatchStatus(change.upper())
    elif change == "ineligible":
        second.candidate.eligible_for_live = False
    elif change == "flag":
        second.candidate.safety_flags.append("P0_TEST")
    else:
        second.candidate.patch.target = "portfolio.leverage"
        second.candidate.patch.new_value = 10
    for _ in range(2):
        with pytest.raises(ValueError, match="not accepted"):
            materialize_promotion_proposals([proposal], ROOT)
        assert not ROOT.exists()
        assert proposal.output_dir is None

    allowed = build_promotion_proposals(decisions[:1])[0]
    materialize_promotion_proposals([allowed], ROOT)
    rows = json.loads((allowed.output_dir / "config_patches.json").read_text())
    assert [row["patch"]["id"] for row in rows] == ["first"]


@pytest.mark.parametrize(
    "decision, patch",
    [
        ("REJECTED_BY_POLICY", "APPLIED_OFFLINE"),
        ("ACCEPTED_FOR_PROPOSAL", "REJECTED"),
        ("PENDING", "PROMOTED"),
    ],
)
def test_direct_bundle_writer_rechecks_decision_and_patch(decision, patch, monkeypatch):
    from src.governance.promotion_loop import proposal_output_v1

    row = {"decision_status": decision, "patch": {"status": patch}}
    monkeypatch.setattr(
        proposal_output_v1,
        "render_reviewed_proposal",
        lambda proposal: (json.dumps({"num_decisions": 1}), json.dumps([row]), "trial"),
    )
    with pytest.raises(ValueError, match="not accepted"):
        proposal_output_v1.publish_proposal(ROOT, "trial", proposal=_proposal())
    assert not ROOT.exists()


@pytest.mark.parametrize("count", [0, 2, True, None, "1"])
def test_direct_bundle_writer_rejects_misreported_count(count, monkeypatch):
    from src.governance.promotion_loop import proposal_output_v1

    row = {"decision_status": "ACCEPTED_FOR_PROPOSAL", "patch": {"status": "APPLIED_OFFLINE"}}
    monkeypatch.setattr(
        proposal_output_v1,
        "render_reviewed_proposal",
        lambda proposal: (json.dumps({"num_decisions": count}), json.dumps([row]), "trial"),
    )
    with pytest.raises(ValueError, match="not accepted"):
        proposal_output_v1.publish_proposal(ROOT, "trial", proposal=_proposal())
    assert not ROOT.exists()


@pytest.mark.parametrize("when", ["before_bundle", "after_bundle"])
@pytest.mark.parametrize(
    "change", ["target", "value", "type", "metadata", "source", "tags", "reasons"]
)
def test_decision_is_bound_to_the_reviewed_input(when, change):
    from src.governance.promotion_loop import (
        PromotionCandidate,
        build_promotion_proposals,
        filter_candidates_for_live,
    )
    from src.meta.learning_loop.models import ConfigPatch, PatchStatus

    patch = ConfigPatch(
        "case",
        "research.window",
        2,
        1,
        status=PatchStatus.APPLIED_OFFLINE,
        source_experiment_id="original",
        meta={"nested": ["first"]},
    )
    candidate = PromotionCandidate(patch, eligible_for_live=True)
    decisions = filter_candidates_for_live([candidate])
    if when == "after_bundle":
        proposal = build_promotion_proposals(decisions)[0]
    if change == "target":
        patch.target = "research.other"
    elif change == "value":
        patch.new_value = 5
    elif change == "type":
        patch.new_value = True
    elif change == "metadata":
        patch.meta["nested"][0] = "changed"
    elif change == "source":
        patch.source_experiment_id = "other"
    elif change == "tags":
        candidate.tags.append("other")
    else:
        decisions[0].reasons.append("other")
    if when == "before_bundle":
        proposal = build_promotion_proposals(decisions)[0]
    for _ in range(2):
        with pytest.raises(ValueError, match="not accepted"):
            materialize_promotion_proposals([proposal], ROOT)
        assert not ROOT.exists()
        assert proposal.output_dir is None

    # Only a fresh evaluation can carry the changed candidate forward.
    fresh = build_promotion_proposals(filter_candidates_for_live([candidate]))[0]
    paths = materialize_promotion_proposals([fresh], ROOT)
    assert materialize_promotion_proposals([fresh], ROOT) == paths


def test_direct_writer_cannot_publish_an_unbound_acceptance():
    from src.governance.promotion_loop.proposal_output_v1 import publish_proposal

    row = {
        "decision_status": "ACCEPTED_FOR_PROPOSAL",
        "patch": {"status": "APPLIED_OFFLINE", "target": "other", "new_value": 1},
    }
    with pytest.raises(ValueError, match="not accepted"):
        publish_proposal(
            ROOT,
            "trial",
            metadata=json.dumps({"num_decisions": 1}),
            patches=json.dumps([row]),
            checklist="trial",
        )
    assert not ROOT.exists()


def test_relabeling_a_refusal_does_not_authorize_publication():
    from src.governance.promotion_loop import (
        DecisionStatus,
        PromotionCandidate,
        SafetyConfig,
        filter_candidates_for_live,
    )
    from src.governance.promotion_loop.proposal_output_v1 import publish_proposal
    from src.meta.learning_loop.models import ConfigPatch, PatchStatus

    patch = ConfigPatch("case", "research.window", 1, 2, status=PatchStatus.APPLIED_OFFLINE)
    candidate = PromotionCandidate(patch)
    decision = filter_candidates_for_live([candidate], safety_config=SafetyConfig())[0]
    assert decision.status is DecisionStatus.REJECTED_BY_POLICY
    assert decision.audit_receipt is not None
    log = Path(decision.audit_receipt.path)
    before = log.read_bytes()
    candidate.eligible_for_live = True
    decision.status = DecisionStatus.ACCEPTED_FOR_PROPOSAL
    decision.reasons.clear()
    proposal = _proposal()
    proposal.decisions.append(decision)
    with pytest.raises(ValueError, match="not accepted"):
        publish_proposal(ROOT, "trial", proposal=proposal)
    assert log.read_bytes() == before
    assert not ROOT.exists()
