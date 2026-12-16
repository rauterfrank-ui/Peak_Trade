"""
Data models for the Promotion Loop v0.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.meta.learning_loop.models import ConfigPatch, PatchStatus


class DecisionStatus(str, Enum):
    """Governance decision state for a promotion candidate."""

    PENDING = "PENDING"
    REJECTED_BY_POLICY = "REJECTED_BY_POLICY"
    REJECTED_BY_SANITY_CHECK = "REJECTED_BY_SANITY_CHECK"
    ACCEPTED_FOR_PROPOSAL = "ACCEPTED_FOR_PROPOSAL"


@dataclass
class PromotionCandidate:
    """
    Wrapper around a ConfigPatch with additional governance metadata.
    """

    patch: ConfigPatch
    tags: List[str] = field(default_factory=list)
    eligible_for_live: bool = False
    notes: Optional[str] = None
    safety_flags: List[str] = field(default_factory=list)  # P0/P1 safety violations


@dataclass(frozen=True)
class PromotionAuditReceipt:
    """Location and digest of one verified JSONL record, including its newline."""

    path: str
    offset_bytes: int
    length_bytes: int
    sha256: str


@dataclass
class PromotionDecision:
    """
    Result of running governance filters on a PromotionCandidate.
    """

    candidate: PromotionCandidate
    status: DecisionStatus
    reasons: List[str] = field(default_factory=list)
    audit_receipt: Optional[PromotionAuditReceipt] = field(default=None, init=False, compare=False)


@dataclass
class PromotionProposal:
    """
    A collection of accepted candidates bundled into a single promotion unit.
    """

    proposal_id: str
    title: str
    description: str
    decisions: List[PromotionDecision] = field(default_factory=list)

    meta: Dict[str, Any] = field(default_factory=dict)
    output_dir: Optional[Path] = None
