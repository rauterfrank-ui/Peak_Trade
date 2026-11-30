"""OKX client order ID construction and wire-format limits."""

from __future__ import annotations

import re

CLIENT_ORDER_ID_MAX_LENGTH = 32
CLIENT_ORDER_ID_ALLOWED_PATTERN = re.compile(r"^[A-Za-z0-9]+$")


def environment_namespace(environment: str) -> str:
    normalized = environment.strip().lower()
    if normalized in {"production", "prod", "live"}:
        return "prod"
    if normalized in {"shadow", "paper", "testnet", "demo"}:
        return "demo"
    return normalized or "unknown"


def build_client_order_id(
    *,
    run_id: str,
    session_id: str,
    intent_id: str,
    environment: str,
    instrument_id: str,
    sequence: int = 0,
) -> str:
    run_short = re.sub(r"[^a-f0-9]", "", run_id.lower())[:8] or "00000000"
    intent_short = re.sub(r"[^a-f0-9]", "", intent_id.lower())[:8] or "00000000"
    env_ns = environment_namespace(environment)
    seq = format(sequence, "02x")[-2:]
    candidate = f"ptokxe{env_ns}{run_short}{intent_short}{seq}"
    if len(candidate) > CLIENT_ORDER_ID_MAX_LENGTH:
        overflow = len(candidate) - CLIENT_ORDER_ID_MAX_LENGTH
        candidate = candidate[overflow:]
    return candidate[:CLIENT_ORDER_ID_MAX_LENGTH]
