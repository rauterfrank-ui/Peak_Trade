"""Chronological key for an explicitly offset capture time with nanosecond precision."""

from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import Any


def capture_order_key_v1(value: Any) -> tuple[datetime, int]:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("public fact capture timestamp missing")
    match = re.fullmatch(
        r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?(Z|[+-]\d{2}:\d{2})", value
    )
    if match is None:
        raise ValueError("public fact capture timestamp invalid or timezone missing")
    try:
        parsed = datetime.fromisoformat(match[1] + match[3].replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("public fact capture timestamp invalid") from exc
    return parsed.astimezone(timezone.utc), int((match[2] or "").ljust(9, "0"))
