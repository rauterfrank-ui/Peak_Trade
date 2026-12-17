"""
Data models for the Promotion Loop v0.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime
from hashlib import sha256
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

    _review_digest: str | None = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        # Bind the original verdict before the optional audit receipt is attached.
        self._review_digest = self._digest()

    def _digest(self) -> str | None:
        def encode(value: Any) -> str:
            if isinstance(value, datetime):
                return value.isoformat()
            raise TypeError("Unsupported proposal value")

        try:
            body = json.dumps(
                [self.status, asdict(self.candidate), self.reasons],
                sort_keys=True,
                allow_nan=False,
                default=encode,
            )
        except (TypeError, ValueError, RecursionError):
            # Invalid data must not prevent a rejection from being reported.
            return None
        return sha256(body.encode()).hexdigest()

    def matches_review(self) -> bool:
        return self._review_digest is not None and self._review_digest == self._digest()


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
