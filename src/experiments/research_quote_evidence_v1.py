"""Contract for a prospective, public OKX spread observation."""

import hashlib
import json
import math
import re
from datetime import datetime, timezone, timedelta
from decimal import Decimal

SURFACE = "RESEARCH_PUBLIC_QUOTE"
URL = "https://eea.okx.com/api/v5/market/ticker?instId=ETH-USDT-SWAP"
METRIC = "quoted_half_spread_bps_vs_conservative_half_spread_per_leg_v1"


def utc(stamp):
    if not isinstance(stamp, str) or not stamp.endswith("Z"):
        raise ValueError("RESEARCH_QUOTE_UTC_REQUIRED")
    return datetime.fromisoformat(stamp[:-1] + "+00:00")


def ticker_url(native, kind):
    suffix = {"SWAP": "SWAP", "FUTURES": "[0-9]{6}"}.get(kind)
    if not suffix or not re.fullmatch(r"[A-Z0-9_]+-[A-Z0-9_]+-" + suffix, native):
        raise ValueError("RESEARCH_QUOTE_INVALID_CONTRACT")
    return "https://eea.okx.com/api/v5/market/ticker?instId=" + native


def observed_bps(proof):
    plan = proof["plan"]
    native, kind = "ETH-USDT-SWAP", "SWAP"
    if "scheduled_contract" in plan:
        contract = plan["scheduled_contract"]
        native, kind = contract["native"], contract["kind"]
    if plan["source"] != ticker_url(native, kind) or plan["metric"] != METRIC:
        raise ValueError("RESEARCH_QUOTE_SOURCE_MISMATCH")
    payload = json.loads(proof["response_utf8"])
    if payload["code"] != "0" or len(payload["data"]) != 1:
        raise ValueError("RESEARCH_QUOTE_SINGLE_TICKER_REQUIRED")
    row = payload["data"][0]
    if row["instId"] != native or row["instType"] != kind:
        raise ValueError("RESEARCH_QUOTE_INSTRUMENT_MISMATCH")
    event = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(milliseconds=int(row["ts"]))
    registered, received = utc(plan["registered"]), utc(proof["received"])
    if not registered < event <= received <= registered + timedelta(minutes=1):
        raise ValueError("RESEARCH_QUOTE_OUTSIDE_REGISTERED_MINUTE")
    bid, ask = Decimal(row["bidPx"]), Decimal(row["askPx"])
    if not bid.is_finite() or not ask.is_finite() or not 0 < bid <= ask:
        raise ValueError("RESEARCH_QUOTE_INVALID_BOOK")
    return float(10000 * (ask - bid) / (ask + bid))


def evidence_digest(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()


def validate_quote_record(record):
    proof = record["research_quote_evidence"]
    plan = proof["plan"]
    (row,) = record["dimension_results"]
    refs = {(r["ref"], r["digest"]) for r in record["evidence_refs"]}
    if not (
        plan["experiment_id"] == record["experiment_id"]
        and plan["identity_digest"] == record["experiment_identity"]["identity_digest"]
        and record["created_at"] == proof["received"]
        and record["metric_definitions"] == METRIC
        and record["threshold_policy_digest"] == evidence_digest(plan)
        and ("observation.json", evidence_digest(proof)) in refs
        and (plan["experiment_id"], plan["memory_digest"]) in refs
        and row["name"] == "spread"
        and row["unit"] == "bps"
        and row["observed"] == observed_bps(proof)
        and row["expected"] == plan["model_half_spread_bps"]
        and row["threshold"] == plan["tolerance_bps"]
        and math.isfinite(row["threshold"])
        and row["threshold"] >= 0
    ):
        raise ValueError("RESEARCH_QUOTE_BINDING_MISMATCH")
