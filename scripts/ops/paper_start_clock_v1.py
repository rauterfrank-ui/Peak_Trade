"""Non-economic evidence for the first public packet of independent Paper 2/5."""

from datetime import datetime
from hashlib import sha256
import json
from time import time

from src.ops.full_core_live_path_composition_root_v1.natural_enter_cross_session_outcome_closure_v1.retention_v1 import (
    immutable_json_v1,
)
from src.ops.nonlive_write_paths_v1 import require_nonlive_write_paths_v1

MISMATCH = "ZKP_PAPER_G17_AND_C1_CLOCK_MISMATCH"


def clocks(folder, label):
    """Use only the original responses. Exchange events and local receipt times differ."""
    raw = (folder / "receipts.json").read_bytes()
    receipts = json.loads(raw)
    result = {"receipts_sha256": sha256(raw).hexdigest()}
    for key in ("trade-candles", "mark-candles", "mark"):
        record = receipts[key]
        path = folder / (key + ".json")
        if (
            path.resolve() != path
            or record["file"] != str(path)
            or record["pretrade_decision_id"] != label + ":" + key
        ):
            raise ValueError("PAPER_CLOCK_FOREIGN_RECEIPT")
        body = path.read_bytes()
        if sha256(body).hexdigest() != record["body_sha256"]:
            raise ValueError("PAPER_CLOCK_CHANGED_BODY")
        rows = json.loads(body)["data"]
        received = datetime.fromisoformat(record["acquired_at_utc"].replace("Z", "+00:00"))
        if received.utcoffset() is None:
            raise ValueError("PAPER_CLOCK_ZONE_REQUIRED")
        result[key + "_received"] = received.timestamp()
        if key == "mark":
            result["mark_event_ms"] = int(rows[0]["ts"])
        else:
            result[key + "_open_ms"] = max(
                (int(row[0]) for row in rows if row[-1] == "1"), default=None
            )
    return result


def diagnosis(root, config, folder, reason, known):
    record = dict(
        schema="paper.initial_market_rejection.v1",
        session=root.name,
        lane=config["lane"],
        instrument=config["canonical_instrument_id"],
        selection=config["n5_source"]["selection_digest"],
        revision=config["n5_source"]["repository_sha"],
        reason=reason,
        known_at=known,
        authority="NONE",
    )
    if reason == MISMATCH:
        record.update(clocks(folder, root.name + ":0"))
    return record


def initial_packet(capture, policy, root, config):
    folder = root.with_name(root.name + "-inputs")
    try:
        return capture(policy, label=root.name + ":0", output=folder)
    except (ValueError, RuntimeError, OSError, KeyError, TypeError) as exc:
        # Never persist raw exceptions, subprocess output, headers or account data.
        code = str(exc)
        reason = (
            code
            if code
            in {
                MISMATCH,
                "ZKP_PAPER_FUNDING_CLOCK_OR_BOUNDS_INVALID",
                "ZKP_PAPER_FINALIZED_TRADE_C1_REQUIRED",
                "PAPER_FUNDING_GENERATION_ENDED",
            }
            else "PAPER_INITIAL_PACKET_REJECTED"
        )
        target = root.with_name(root.name + "-prestart") / "rejection.json"
        require_nonlive_write_paths_v1(target)
        immutable_json_v1(target, diagnosis(root, config, folder, reason, time()))
        raise
