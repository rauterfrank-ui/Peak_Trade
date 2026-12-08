"""Research-only, decision-bound Core evidence for a sealed ETH acquisition."""

import re
from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from datetime import datetime
from enum import Enum
from decimal import Decimal

from src.experiments.canonical_research_prepared_execution_v1 import digest_v1, publish_v1
from src.ops.full_core_live_path_composition_root_v1.current_core_entry_assessment_frame_v1 import (
    read_current_core_entry_assessment_frame_v1,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_sidestate_confirmation_cursor_v1 import (
    parse_current_productive_sidestate_confirmation_cursor_v1,
)


def core_directory(root, receipt):
    execution = receipt["core_execution"]
    if not isinstance(execution, str) or not re.fullmatch(r"[a-f0-9]{32}", execution):
        raise ValueError("invalid Core execution ID")
    return root / "core" / execution


def core_filename(decision_id):
    if not isinstance(decision_id, str) or not re.fullmatch(r"decision-[0-9a-f]{32}", decision_id):
        raise ValueError("invalid Core decision ID")
    return decision_id + ".json"


def _plain(value):
    if isinstance(value, Enum):
        return _plain(value.value)
    if is_dataclass(value):
        return {field.name: _plain(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, Mapping):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, Decimal):
        return {"decimal": str(value)}
    if isinstance(value, datetime):
        return value.isoformat()
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise TypeError(f"unsupported Core evidence field: {type(value).__name__}")


def verify_core(body, row, event, acquisition, source, ordinal):
    decision = row["decision_id"]
    cycle = body["result"]["cycle"]
    replay = cycle["replay"]
    if (
        body["decision_id"] != decision
        or body["acquisition_id"] != acquisition
        or body["source_digest"] != source
        or body["ordinal"] != ordinal
        or body["observation"] != event
        or digest_v1(event) != row["observation_digest"]
        or replay["evidence"]["decision_id"] != decision
        or cycle["decision_outcome"] != row["outcome"]
        or body["result"]["status"] != row["status"]
    ):
        raise ValueError("Core evidence does not belong to this decision and observation")
    if body["cursor"] is None:
        if row["status"] != "BLOCKED" or cycle["outgoing_cursor"] is not None:
            raise ValueError("missing outgoing Core cursor")
        return
    cursor = parse_current_productive_sidestate_confirmation_cursor_v1(body["cursor"])
    parts = read_current_core_entry_assessment_frame_v1(cursor)
    if parts["parent"]["decision_id"] != decision or (
        replay["intermediate"]["state_switch"]["trading_epoch"]
        != cursor.last_evaluated_trading_epoch
    ):
        raise ValueError("Core frame decision or epoch mismatch")


def store_core(folder, result, row, event, acquisition, source, ordinal):
    body = dict(
        schema="eth_mark_core_evidence.v1",
        decision_id=row["decision_id"],
        acquisition_id=acquisition,
        source_digest=source,
        ordinal=ordinal,
        observation=event,
        result=_plain(result),
        cursor=result.cycle.outgoing_cursor.to_dict() if result.cycle.outgoing_cursor else None,
    )
    verify_core(body, row, event, acquisition, source, ordinal)
    publish_v1(folder / core_filename(row["decision_id"]), body)
    return digest_v1(body)
