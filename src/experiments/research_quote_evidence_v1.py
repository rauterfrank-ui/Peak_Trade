"""Contract for a prospective, public OKX spread observation."""

import hashlib
import json
import math
import re
from datetime import datetime, timezone, timedelta
from decimal import Decimal, Context, localcontext

SURFACE = "RESEARCH_PUBLIC_QUOTE"
URL = "https://eea.okx.com/api/v5/market/ticker?instId=ETH-USDT-SWAP"
METRIC = "quoted_half_spread_bps_vs_conservative_half_spread_per_leg_v1"


def utc(stamp):
    if not isinstance(stamp, str) or not re.fullmatch(
        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?Z", stamp
    ):
        raise ValueError("RESEARCH_QUOTE_UTC_REQUIRED")
    return datetime.fromisoformat(stamp[:-1] + "+00:00")


def ticker_url(native, kind):
    suffix = {"SWAP": "SWAP", "FUTURES": "[0-9]{6}"}.get(kind)
    if not suffix or not re.fullmatch(r"[A-Z0-9_]+-[A-Z0-9_]+-" + suffix, native):
        raise ValueError("RESEARCH_QUOTE_INVALID_CONTRACT")
    return "https://eea.okx.com/api/v5/market/ticker?instId=" + native


def _instant(stamp):
    # datetime alone drops the last three digits of a nanosecond timestamp.
    return utc(stamp), stamp[:-1].partition(".")[2].ljust(9, "0")[6:]


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("RESEARCH_QUOTE_DUPLICATE_KEY")
    return obj


def observed_bps(proof):
    plan = proof["plan"]
    native, kind = "ETH-USDT-SWAP", "SWAP"
    if "scheduled_contract" in plan:
        contract = plan["scheduled_contract"]
        native, kind = contract["native"], contract["kind"]
    if plan["source"] != ticker_url(native, kind) or plan["metric"] != METRIC:
        raise ValueError("RESEARCH_QUOTE_SOURCE_MISMATCH")
    payload = json.loads(proof["response_utf8"], object_pairs_hook=_unique)
    if payload["code"] != "0" or len(payload["data"]) != 1:
        raise ValueError("RESEARCH_QUOTE_SINGLE_TICKER_REQUIRED")
    row = payload["data"][0]
    if row["instId"] != native or row["instType"] != kind:
        raise ValueError("RESEARCH_QUOTE_INSTRUMENT_MISMATCH")
    if not isinstance(row["ts"], str) or not re.fullmatch(r"[0-9]{1,15}", row["ts"]):
        raise ValueError("RESEARCH_QUOTE_EVENT_MILLISECONDS_REQUIRED")
    try:
        event = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(milliseconds=int(row["ts"]))
    except OverflowError as exc:
        raise ValueError("RESEARCH_QUOTE_EVENT_MILLISECONDS_REQUIRED") from exc
    registered, received = _instant(plan["registered"]), _instant(proof["received"])
    if (
        not registered
        < (event, "000")
        <= received
        <= (registered[0] + timedelta(minutes=1), registered[1])
    ):
        raise ValueError("RESEARCH_QUOTE_OUTSIDE_REGISTERED_MINUTE")
    if not all(
        isinstance(row[k], str) and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", row[k])
        for k in ("askPx", "bidPx")
    ):
        raise ValueError("RESEARCH_QUOTE_INVALID_BOOK")
    bid, ask = Decimal(row["bidPx"]), Decimal(row["askPx"])
    if not bid.is_finite() or not ask.is_finite() or not 0 < bid <= ask:
        raise ValueError("RESEARCH_QUOTE_INVALID_BOOK")
    with localcontext(Context(prec=28)):
        return float(10000 * (ask - bid) / (ask + bid))


def evidence_digest(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()


def validate_quote_record(record):
    proof = record["research_quote_evidence"]
    plan = proof["plan"]
    (row,) = record["dimension_results"]
    refs = {(r["ref"], r["digest"]) for r in record["evidence_refs"]}
    if not all(
        type(plan[k]) in (int, float) and math.isfinite(plan[k]) and plan[k] >= 0
        for k in ("model_half_spread_bps", "tolerance_bps")
    ):
        raise ValueError("RESEARCH_QUOTE_PLAN_VALUES")
    if (
        "scheduled_contract" in plan
        and plan["scheduled_contract"]["tolerance_bps"] != plan["tolerance_bps"]
    ):
        raise ValueError("RESEARCH_QUOTE_CONTRACT_TOLERANCE")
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
