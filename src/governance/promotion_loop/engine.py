"""
Core engine functions for the Promotion Loop v0.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Iterable, List, Optional

from src.meta.learning_loop.models import ConfigPatch, PatchStatus

from .models import (
    DecisionStatus,
    PromotionCandidate,
    PromotionDecision,
    PromotionProposal,
)
from .policy import AutoApplyPolicy
from .safety import (
    SafetyConfig,
    apply_safety_filters,
    check_global_promotion_lock,
    has_p0_violations,
    write_audit_log_entry,
)


def build_promotion_candidates_from_patches(
    patches: Iterable[ConfigPatch],
) -> List[PromotionCandidate]:
    """
    Build PromotionCandidate objects from ConfigPatch instances.

    v0 heuristic:
    - Only consider patches with status APPLIED_OFFLINE or PROMOTED.
    - Tag candidates based on target heuristics (very simple).
    - eligible_for_live bleibt False (muss explizit gesetzt werden).
    """
    candidates: List[PromotionCandidate] = []

    for patch in patches:
        if patch.status not in (PatchStatus.APPLIED_OFFLINE, PatchStatus.PROMOTED):
            continue

        tags: List[str] = []
        target_lower = patch.target.lower()
        if "leverage" in target_lower:
            tags.append("leverage")
        if "risk" in target_lower:
            tags.append("risk")
        if "macro" in target_lower:
            tags.append("macro")
        if "trigger" in target_lower:
            tags.append("trigger")

        candidate = PromotionCandidate(
            patch=patch,
            tags=tags,
            eligible_for_live=False,
            notes="Initial candidate built from ConfigPatch; eligibility must be set by policy or operator.",
        )
        candidates.append(candidate)

    return candidates


def filter_candidates_for_live(
    candidates: Iterable[PromotionCandidate],
    safety_config: Optional[SafetyConfig] = None,
    mode: str = "manual_only",
) -> List[PromotionDecision]:
    """
    Apply conservative governance filters to candidates.

    v1 implementation:
    - Apply P0 safety filters (blacklist, bounds, guardrails)
    - Reject candidates with P0 violations for bounded_auto
    - Reject candidates not marked as eligible_for_live
    - Extra sanity checks (Leverage-Hardlimit)

    Args:
        candidates: Promotion candidates to filter
        safety_config: Safety configuration (P0/P1 settings)
        mode: Promotion mode (manual_only, bounded_auto, disabled)

    Returns:
        List of promotion decisions
    """
    decisions: List[PromotionDecision] = []

    MAX_LEVERAGE_HARD_LIMIT = 3.0

    for candidate in candidates:
        reasons: List[str] = []

        # Apply P0 safety filters
        if safety_config:
            apply_safety_filters(candidate, safety_config, mode)

        # Check eligibility
        if not candidate.eligible_for_live:
            reasons.append("candidate not marked as eligible_for_live")
            decision = PromotionDecision(
                candidate=candidate,
                status=DecisionStatus.REJECTED_BY_POLICY,
                reasons=reasons,
            )
            decisions.append(decision)

            # P1: Write audit log
            if safety_config:
                decision.audit_receipt = write_audit_log_entry(
                    candidate, decision, mode, safety_config
                )

            continue

        # Check for P0 violations
        if has_p0_violations(candidate):
            reasons.append("candidate has P0 safety violations")
            reasons.extend(candidate.safety_flags)
            decision = PromotionDecision(
                candidate=candidate,
                status=DecisionStatus.REJECTED_BY_POLICY,
                reasons=reasons,
            )
            decisions.append(decision)

            # P1: Write audit log
            if safety_config:
                decision.audit_receipt = write_audit_log_entry(
                    candidate, decision, mode, safety_config
                )

            continue

        # Legacy sanity check: Leverage hard limit
        target = candidate.patch.target.lower()
        if "leverage" in target:
            new_value = candidate.patch.new_value
            if isinstance(new_value, (int, float)) and new_value > MAX_LEVERAGE_HARD_LIMIT:
                reasons.append(
                    f"new leverage value {new_value} exceeds hard limit {MAX_LEVERAGE_HARD_LIMIT}"
                )
                decision = PromotionDecision(
                    candidate=candidate,
                    status=DecisionStatus.REJECTED_BY_SANITY_CHECK,
                    reasons=reasons,
                )
                decisions.append(decision)

                # P1: Write audit log
                if safety_config:
                    decision.audit_receipt = write_audit_log_entry(
                        candidate, decision, mode, safety_config
                    )

                continue

        # Accepted
        decision = PromotionDecision(
            candidate=candidate,
            status=DecisionStatus.ACCEPTED_FOR_PROPOSAL,
            reasons=reasons,
        )
        decisions.append(decision)

        # P1: Write audit log
        if safety_config:
            decision.audit_receipt = write_audit_log_entry(candidate, decision, mode, safety_config)

    return decisions


def build_promotion_proposals(
    decisions: Iterable[PromotionDecision],
    *,
    proposal_id_prefix: str = "live_promotion",
) -> List[PromotionProposal]:
    """
    Group accepted decisions into a single PromotionProposal (v0: genau eines).
    """
    accepted = [d for d in decisions if d.status is DecisionStatus.ACCEPTED_FOR_PROPOSAL]

    if not accepted:
        return []

    now = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    proposal_id = f"{proposal_id_prefix}_{now}"

    proposal = PromotionProposal(
        proposal_id=proposal_id,
        title=f"Live Promotion Proposal ({now})",
        description="Auto-generated proposal from accepted promotion candidates.",
        decisions=accepted,
        meta={
            "generated_at": now,
            "num_candidates": len(accepted),
        },
    )
    return [proposal]


def materialize_promotion_proposals(
    proposals: Iterable[PromotionProposal],
    base_dir: Path,
) -> List[Path]:
    """
    Write proposal artifacts to disk under reports/live_promotion/<proposal_id>/.
    """
    from .proposal_output_v1 import publish_proposal

    written_paths: List[Path] = []
    for proposal in proposals:
        paths = publish_proposal(base_dir, proposal.proposal_id, proposal=proposal)
        proposal.output_dir = paths[0].parent
        written_paths.extend(paths)

    return written_paths


def render_reviewed_proposal(proposal: PromotionProposal) -> tuple[str, str, str]:
    # Use one snapshot for the decision check, patch list and operator checklist.
    proposal = deepcopy(proposal)
    meta_payload = {
        "proposal_id": proposal.proposal_id,
        "title": proposal.title,
        "description": proposal.description,
        "meta": proposal.meta,
        "num_decisions": len(proposal.decisions),
    }
    patches_payload = []
    for decision in proposal.decisions:
        # A caller can supply a bundle directly or change a candidate after
        # selection. Recheck the existing flags and sanity rules without
        # appending a second audit entry or granting any new eligibility.
        candidate = decision.candidate
        if (
            not decision.matches_review()
            or decision.status is not DecisionStatus.ACCEPTED_FOR_PROPOSAL
            or candidate.eligible_for_live is not True
            or filter_candidates_for_live([candidate])[0].status
            is not DecisionStatus.ACCEPTED_FOR_PROPOSAL
        ):
            raise ValueError("Proposal decision not accepted")
        patch_dict = asdict(candidate.patch)
        patches_payload.append(
            {
                "decision_status": decision.status.value,
                "decision_reasons": decision.reasons,
                "candidate_tags": decision.candidate.tags,
                "patch": patch_dict,
            }
        )
    return _to_json(meta_payload), _to_json(patches_payload), _build_operator_checklist_md(proposal)


def apply_proposals_to_live_overrides(
    proposals: Iterable[PromotionProposal],
    *,
    policy: AutoApplyPolicy,
    live_override_path: Path,
) -> Optional[Path]:
    """
    Legacy live-override writer. Permanently fail-closed.

    Signature retained for call-site compatibility. Never creates, reads,
    or mutates override files. Always returns None.
    """
    del proposals, policy, live_override_path
    return None


def _to_json(obj: object) -> str:
    """Helper to convert object to JSON string."""
    import json
    from datetime import datetime

    def json_serial(o):
        """JSON serializer for objects not serializable by default json code"""
        if isinstance(o, datetime):
            return o.isoformat()
        raise TypeError(f"Type {type(o)} not serializable")

    return json.dumps(obj, indent=2, sort_keys=True, default=json_serial)


def _build_operator_checklist_md(proposal: PromotionProposal) -> str:
    """Build operator checklist markdown for a proposal."""
    lines = []
    lines.append(f"# Live Promotion Proposal: {proposal.proposal_id}")
    lines.append("")
    lines.append(f"**Title:** {proposal.title}")
    lines.append("")
    lines.append(f"**Description:** {proposal.description}")
    lines.append("")
    lines.append("## Summary")
    lines.append(f"- Generated at: {proposal.meta.get('generated_at', 'n/a')}")
    lines.append(f"- Number of accepted candidates: {len(proposal.decisions)}")
    lines.append("")

    # Check for P0 violations
    has_p0 = any(
        any(f.startswith("P0_") for f in d.candidate.safety_flags) for d in proposal.decisions
    )
    if has_p0:
        lines.append("## ⚠️ Safety Warnings")
        lines.append("")
        lines.append("**WARNING:** Some candidates have P0 safety violations.")
        lines.append("These candidates CANNOT be auto-promoted in bounded_auto mode.")
        lines.append("Manual review and approval is required.")
        lines.append("")

    lines.append("## Checklist")
    lines.append("- [ ] Review each patch and confirm it is safe for live.")
    lines.append("- [ ] Verify that no R&D strategies are being promoted.")
    lines.append("- [ ] Verify risk limits and leverage bounds.")
    lines.append("- [ ] Check that no P0 safety violations are present.")
    lines.append("- [ ] Run additional TestHealth / backtests if needed.")
    lines.append("- [ ] Perform Go/No-Go decision according to the governance runbook.")
    lines.append("")
    lines.append("## Patches")
    for idx, decision in enumerate(proposal.decisions, start=1):
        patch = decision.candidate.patch
        candidate = decision.candidate

        lines.append(f"### Patch {idx}: {patch.id}")
        lines.append(f"- Target: `{patch.target}`")
        lines.append(f"- Old value: `{patch.old_value}`")
        lines.append(f"- New value: `{patch.new_value}`")
        lines.append(
            f"- Confidence: `{patch.confidence_score:.3f}`"
            if patch.confidence_score
            else "- Confidence: N/A"
        )
        lines.append(f"- Tags: {', '.join(candidate.tags) or '(none)'}")

        # Show safety flags if present
        if candidate.safety_flags:
            lines.append(f"- **Safety Flags:** {', '.join(candidate.safety_flags)}")

        if decision.reasons:
            lines.append(f"- Decision notes: {', '.join(decision.reasons)}")
        lines.append("")

    return "\n".join(lines)
