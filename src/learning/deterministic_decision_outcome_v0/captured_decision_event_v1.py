"""Read the original DDO decision and its event time for horizon binding."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping

from src.learning.deterministic_decision_outcome_v0.capture_v0 import DdoCaptureBindingV0
from src.learning.deterministic_decision_outcome_v0.common_v0 import (
    SCHEMA_NAME_DECISION_EVENT,
    require_event_time_utc,
)
from src.learning.deterministic_decision_outcome_v0.double_play_input_evidence_v1 import (
    PRODUCER_ID as DOUBLE_PLAY_PRODUCER_ID,
)


def _correlation_matches(record: Mapping[str, Any], correlation_id: str) -> bool:
    corr = record.get("correlation_id")
    return isinstance(corr, str) and corr == correlation_id


def _seam_rank(record: Mapping[str, Any]) -> int:
    if record.get("producer_id") == DOUBLE_PLAY_PRODUCER_ID:
        return 0
    return 1


def resolve_decision_event_from_capture_binding_v1(
    binding: DdoCaptureBindingV0 | None,
    *,
    correlation_id: str,
    cycle_id: str | None = None,
) -> dict[str, Any] | None:
    """Pick the best decision_event row for this correlation from in-memory capture."""
    if binding is None or not binding.enabled:
        return None
    candidates: list[dict[str, Any]] = []
    for record in binding.captured_records:
        if record.get("schema_name") != SCHEMA_NAME_DECISION_EVENT:
            continue
        if not _correlation_matches(record, correlation_id):
            continue
        candidates.append(dict(record))
    if not candidates:
        return None
    if cycle_id:
        cycle_matches = [row for row in candidates if row.get("cycle_id") == cycle_id]
        if cycle_matches:
            candidates = cycle_matches
    candidates.sort(key=_seam_rank)
    return candidates[0]


def decision_event_unix_v1(decision_event: Mapping[str, Any]) -> float:
    text = require_event_time_utc(decision_event.get("event_time_utc"), "event_time_utc")
    dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()
