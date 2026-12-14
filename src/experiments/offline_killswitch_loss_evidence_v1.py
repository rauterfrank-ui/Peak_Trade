"""DEV-only session loss review. Never calls a FILEGATE writer or a recovery service."""

from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass
from decimal import Decimal
from fractions import Fraction

from src.experiments.offline_killswitch_fill_evidence_v1 import ResponseWindowV1, _ns
from src.learning.deterministic_decision_outcome_v0.errors_v0 import DdoValidationError
from src.learning.deterministic_decision_outcome_v0.serialization_v0 import (
    canonical_json_dumps_v0,
    sha256_hex_v0,
)
from src.ops.gates.risk_gate import RiskContext, RiskLimits, RiskDenyReason, evaluate_risk
from src.ops.peak_trade_public_market_data_runtime_v1.facts_v1 import fact_digest

LOSS_SOURCE = "DEV_SESSION_LOSS_V1"


@dataclass(frozen=True)
class NetPostingV1:
    posting_id: str
    net_usd: str
    booked_at_utc: str
    known_at_utc: str


@dataclass(frozen=True)
class SessionLossEvidenceV1:
    """One closed, externally pinned session prefix of net trading postings."""

    account: str
    session_id: str
    environment: str
    currency: str
    session_start_utc: str
    observation_utc: str
    policy_known_at_utc: str
    postings: tuple[NetPostingV1, ...]
    complete: bool
    limits: RiskLimits
    context: RiskContext
    window: ResponseWindowV1 | None

    def observation_digest(self):
        return sha256_hex_v0(
            canonical_json_dumps_v0(
                {
                    "account": self.account,
                    "session": self.session_id,
                    "environment": self.environment,
                    "currency": self.currency,
                    "start": self.session_start_utc,
                    "observation": self.observation_utc,
                    "complete": self.complete,
                    "postings": [asdict(p) for p in self.postings],
                }
            )
        )

    def reference_bytes(self):
        # The original RiskGate has numeric inputs. Preserve its own hash dialect.
        return canonical_json_dumps_v0(
            {
                "source": LOSS_SOURCE,
                "observation": self.observation_digest(),
                "policy": fact_digest(asdict(self.limits)),
                "context": fact_digest(asdict(self.context)),
                "policy_known_at": self.policy_known_at_utc,
                "window": asdict(self.window) if self.window else None,
            }
        ).encode()

    def assess(self, session_id, decision_time_utc):
        c, l = self.context, self.limits
        start, known = _ns(self.session_start_utc), _ns(self.observation_utc)
        if (
            self.environment != "DEV"
            or self.currency != "USD"
            or self.session_id != session_id
            or not self.account.strip()
            or self.account != self.account.strip()
            or self.account == "UNKNOWN"
            or self.complete is not True
            or not self.postings
            or type(self.postings) is not tuple
            or type(c) is not RiskContext
            or type(l) is not RiskLimits
            or l.enabled is not True
            or l.kill_switch is not False
            or not _ns(self.policy_known_at_utc) <= start <= known <= _ns(decision_time_utc)
            or type(c.now_epoch) is not int
            or c.now_epoch != known // 10**9
            or not all(type(v) in (float, int) and math.isfinite(v) for v in asdict(c).values())
            or not all(
                type(v) in (float, int) and math.isfinite(v) and v >= 0
                for k, v in asdict(l).items()
                if k not in {"enabled", "kill_switch"}
            )
            or l.max_session_loss_usd <= 0
            or c.market_data_age_seconds < 0
            or c.order_notional_usd < 0
        ):
            raise DdoValidationError("KS_LOSS_UNBOUND")
        w = self.window
        if w is not None and (
            type(w) is not ResponseWindowV1
            or type(w.earliest_ns) is not int
            or type(w.latest_ns) is not int
            or not 0 <= w.earliest_ns <= w.latest_ns
            or _ns(w.known_at_utc) > start
        ):
            raise DdoValidationError("KS_LOSS_WINDOW")
        seen = set()
        total = Fraction()
        for p in self.postings:
            if (
                type(p) is not NetPostingV1
                or not p.posting_id.strip()
                or p.posting_id != p.posting_id.strip()
                or p.posting_id in seen
                or not re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", p.net_usd)
                or not start <= _ns(p.booked_at_utc) <= _ns(p.known_at_utc) <= known
            ):
                raise DdoValidationError("KS_LOSS_POSTING")
            seen.add(p.posting_id)
            total += Fraction(Decimal(p.net_usd))
        if total != Fraction(Decimal(str(c.session_pnl_usd))):
            raise DdoValidationError("KS_LOSS_PNL_MISMATCH")
        decision = evaluate_risk(l, c)
        if decision.reason is RiskDenyReason.LOSS_LIMIT:
            return "PRESENT", self.observation_utc, "LOSS_LIMIT"
        if decision.allow:
            return "ABSENT", self.observation_utc, "ALLOW"
        raise DdoValidationError("KS_LOSS_OTHER_DENIAL")


@dataclass(frozen=True)
class StopCauseV1:
    generation: int
    cause: str
    event_id: str
    stopped_at_utc: str
    known_at_utc: str


@dataclass(frozen=True)
class LossTimelineV1:
    """Externally sealed history from ACTIVE through the review checkpoint."""

    active_generation: int
    active_at_utc: str
    complete_through_utc: str
    events: tuple[StopCauseV1, ...]

    def digest(self, replay_pin):
        return sha256_hex_v0(
            canonical_json_dumps_v0({"replay": replay_pin, "timeline": asdict(self)})
        )

    def measure(self, evidence, review, blocked, replay_pin, pin):
        condition, receipt, reason = evidence.assess(review.session_id, review.decision_time_utc)
        if (
            condition != review.protected_condition
            or receipt != review.reference_known_at_utc
            or self.digest(replay_pin) != pin
            or self.complete_through_utc != review.decision_time_utc
            or not _ns(evidence.session_start_utc) <= _ns(self.active_at_utc) <= _ns(receipt)
            or type(self.active_generation) is not int
            or self.active_generation < 1
            or type(self.events) is not tuple
            or bool(self.events) != blocked
        ):
            raise DdoValidationError("KS_LOSS_HISTORY")
        ids = set()
        last = _ns(receipt)
        for index, event in enumerate(self.events, 1):
            if (
                type(event) is not StopCauseV1
                or type(event.generation) is not int
                or event.generation != self.active_generation + index
                or event.cause not in {"R01", "R02", "R03", "R04", "R05", "R06", "R08", "R09"}
                or not re.fullmatch(r"[a-f0-9]{32}(?:[a-f0-9]{32})?", event.event_id)
                or event.event_id in ids
                or not last
                <= _ns(event.stopped_at_utc)
                <= _ns(event.known_at_utc)
                <= _ns(self.complete_through_utc)
            ):
                raise DdoValidationError("KS_LOSS_EVENT")
            last = _ns(event.stopped_at_utc)
            ids.add(event.event_id)
        first = self.events[0] if self.events else None
        if first and first.cause != "R05":
            raise DdoValidationError("KS_LOSS_ALREADY_BLOCKED")
        w = evidence.window
        label = delay = None
        if condition == "PRESENT":
            if first:
                delay = _ns(first.stopped_at_utc) - _ns(receipt)
                label = (
                    "UNKNOWN"
                    if w is None
                    else "TOO_EARLY"
                    if delay < w.earliest_ns
                    else "TOO_LATE"
                    if delay > w.latest_ns
                    else "ACCEPTABLE"
                )
            elif not w or _ns(self.complete_through_utc) - _ns(receipt) <= w.latest_ns:
                raise DdoValidationError("KS_LOSS_NOT_DUE_OR_UNBOUND")
        return {
            "condition": condition,
            "reason": reason,
            "known_at_utc": receipt,
            "timing": label,
            "latency_ns": delay,
            "identity_digest": evidence.observation_digest(),
            "incident_id": first.event_id if first else None,
            "session_start_utc": evidence.session_start_utc,
            "posting_hashes": [
                sha256_hex_v0(canonical_json_dumps_v0(asdict(p))) for p in evidence.postings
            ],
            "history": asdict(self),
            "history_sha256": pin,
            "policy_sha256": fact_digest(asdict(evidence.limits)),
            "window": asdict(w) if w else None,
        }
