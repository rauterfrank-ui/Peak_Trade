"""Canonical CMC mark / index price provenance for CURRENT productive MV2 cycle.

Composition-root adapter only. Does not bind CMC inside Master V2 / Double Play.
Fail-closed when candle.close is presented as canonical M_t.

RUNTIME_AUTHORIZATION_EFFECT=NONE
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
import re
from typing import Any, Mapping


PRICE_CLASS_CMC_MARK = "CMC_MARK_PRICE"
PRICE_CLASS_INDEX = "INDEX_PRICE"

MARK_SOURCE_OKX_PUBLIC_MARK_PAYLOAD = "OKX_PUBLIC_MARK_PRICE_PAYLOAD"
MARK_SOURCE_CAP24_MARK_SIDECAR = "CAP24_MARK_PRICES_BY_NATIVE_ID_V1"
MARK_SOURCE_EXPLICIT_SYNTHETIC_FIXTURE = "EXPLICIT_SYNTHETIC_FIXTURE_MARK"
INDEX_SOURCE_OKX_MARK_IDX_PX = "OKX_MARK_PAYLOAD_IDX_PX"
INDEX_SOURCE_OKX_TICKER_IDX_PX = "OKX_TICKER_IDX_PX"
INDEX_SOURCE_OKX_INDEX_TICKERS = "OKX_INDEX_TICKERS_IDX_PX"
INDEX_SOURCE_EXPLICIT_TEST_FIXTURE = "EXPLICIT_TEST_FIXTURE_INDEX"

FINALIZATION_CURRENT = "CURRENT"
TEMPORAL_DERIVED_CURRENT = "DERIVED_CURRENT_VALUE"

_OKX_USD_XPERP = re.compile(r"([A-Z0-9]+-USD)_UM_XPERP-[0-9]{6}")

FORBIDDEN_MARK_SOURCES = frozenset(
    {
        "ORDINARY_MARKET_CANDLE_CLOSE",
        "UNPROVEN",
    }
)


class ProductiveCanonicalPriceProvenanceError(ValueError):
    """Fail-closed canonical price provenance violation."""


@dataclass(frozen=True)
class ProductiveCycleCanonicalPriceProvenanceV1:
    """Explicit provenance for mark_px / index_px entering the productive MV2 cycle."""

    mark_price_class: str
    mark_source: str
    mark_px: float
    index_price_class: str
    index_source: str
    index_px: float
    venue_native_id: str
    mark_finalization_state: str
    mark_temporal_class: str
    index_temporal_class: str
    mark_clock_json: str = "null"
    index_clock_json: str = "null"

    def validate_against_cycle_inputs_v1(
        self,
        *,
        mark_px: float,
        index_px: float,
        venue_native_id: str,
        observed_unix: float | None = None,
    ) -> None:
        native = str(venue_native_id or "").strip()
        if native != str(self.venue_native_id or "").strip():
            raise ProductiveCanonicalPriceProvenanceError("CMC_MARK_INSTRUMENT_BINDING_MISMATCH")
        values = (mark_px, index_px, self.mark_px, self.index_px)
        if any(isinstance(value, bool) for value in values):
            raise ProductiveCanonicalPriceProvenanceError(
                "CANONICAL_PRICE_FINITE_POSITIVE_REQUIRED"
            )
        if float(mark_px) != float(self.mark_px):
            raise ProductiveCanonicalPriceProvenanceError("CMC_MARK_PX_PROVENANCE_MISMATCH")
        if float(index_px) != float(self.index_px):
            raise ProductiveCanonicalPriceProvenanceError("INDEX_PX_PROVENANCE_MISMATCH")
        if any(not math.isfinite(float(value)) or float(value) <= 0 for value in values):
            raise ProductiveCanonicalPriceProvenanceError(
                "CANONICAL_PRICE_FINITE_POSITIVE_REQUIRED"
            )
        if self.mark_price_class != PRICE_CLASS_CMC_MARK:
            raise ProductiveCanonicalPriceProvenanceError("MARK_PRICE_CLASS_INVALID")
        if self.index_price_class != PRICE_CLASS_INDEX:
            raise ProductiveCanonicalPriceProvenanceError("INDEX_PRICE_CLASS_INVALID")
        if self.mark_source in FORBIDDEN_MARK_SOURCES:
            raise ProductiveCanonicalPriceProvenanceError("CMC_MARK_SOURCE_FORBIDDEN")
        if self.index_source == self.mark_source and self.index_source not in {
            INDEX_SOURCE_EXPLICIT_TEST_FIXTURE,
        }:
            raise ProductiveCanonicalPriceProvenanceError("INDEX_MARK_SOURCE_COLLAPSE_FORBIDDEN")
        if observed_unix is not None and self.mark_source != MARK_SOURCE_EXPLICIT_SYNTHETIC_FIXTURE:
            self.require_current_mark_clock_v1(observed_unix=observed_unix)

    def _check_index_clock(self, mark_row: Mapping[str, Any], observed_unix: float) -> None:
        if self.index_temporal_class != TEMPORAL_DERIVED_CURRENT:
            raise ValueError("current index class required")
        if self.index_source == INDEX_SOURCE_OKX_MARK_IDX_PX:
            # One original observation and one clock for both fields.
            row = mark_row
        else:
            if mark_row.get("idxPx") not in (None, ""):
                raise ValueError("index source conflicts with mark row")
            if self.index_source == INDEX_SOURCE_OKX_TICKER_IDX_PX:
                identity = self.venue_native_id
            elif self.index_source == INDEX_SOURCE_OKX_INDEX_TICKERS:
                identity = _index_identity(self.venue_native_id)
            else:
                raise ValueError("unproven index source")
            row, _ = _current_row(self.index_clock_json, identity, observed_unix, "index")
        value = row.get("idxPx")
        if (
            isinstance(value, bool)
            or isinstance(self.index_px, bool)
            or not math.isfinite(self.index_px)
            or self.index_px <= 0
            or float(value) != self.index_px
        ):
            raise ValueError("index value mismatch")

    def require_current_mark_clock_v1(self, *, observed_unix: float) -> float:
        """Validate both original price observations and return the Mark event time."""
        try:
            if self.mark_source not in {
                MARK_SOURCE_OKX_PUBLIC_MARK_PAYLOAD,
                MARK_SOURCE_CAP24_MARK_SIDECAR,
            }:
                raise ValueError("mark source unproven")
            if (
                self.mark_finalization_state != FINALIZATION_CURRENT
                or self.mark_temporal_class != TEMPORAL_DERIVED_CURRENT
            ):
                raise ValueError("current mark class required")
            row, event_unix = _current_row(
                self.mark_clock_json, self.venue_native_id, observed_unix, "mark"
            )
            if isinstance(row["markPx"], bool) or float(row["markPx"]) != self.mark_px:
                raise ValueError("original mark identity/value mismatch")
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
            raise ProductiveCanonicalPriceProvenanceError(
                "CURRENT_SCOPE_MARK_CLOCK_INVALID:" + str(exc)
            ) from exc
        try:
            self._check_index_clock(row, observed_unix)
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
            raise ProductiveCanonicalPriceProvenanceError(
                "CURRENT_SCOPE_INDEX_CLOCK_INVALID:" + str(exc)
            ) from exc
        return event_unix


def _digest(payload: Mapping[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


def price_clock_json_v1(payload: Mapping[str, Any], acquired_at: str) -> str:
    return json.dumps(
        dict(payload=payload, captured_at_utc=acquired_at, payload_sha256=_digest(payload)),
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def _current_row(
    clock_json: str, identity: str, observed_unix: float, role: str
) -> tuple[Mapping[str, Any], float]:
    from src.ops.peak_trade_public_market_data_runtime_v1.freshness_v1 import (
        classify_live_mark_price_freshness_v1,
    )

    if isinstance(observed_unix, bool) or not math.isfinite(observed_unix) or observed_unix <= 0:
        raise ValueError("evaluation clock invalid")
    source = json.loads(clock_json)
    if type(source) is not dict or set(source) != {"payload", "captured_at_utc", "payload_sha256"}:
        raise ValueError(f"original {role} observation required")
    payload = source["payload"]
    if (
        type(payload) is not dict
        or payload.get("code") != "0"
        or type(payload.get("data")) is not list
    ):
        raise ValueError(f"original {role} payload invalid")
    if _digest(payload) != source["payload_sha256"]:
        raise ValueError(f"original {role} payload digest mismatch")
    matches = [r for r in payload["data"] if type(r) is dict and r.get("instId") == identity]
    if len(matches) != 1:
        raise ValueError("unique instrument row required")
    row = matches[0]
    stamp = row.get("ts")
    if type(stamp) is not str or not stamp.isascii() or not stamp.isdecimal() or int(stamp) <= 0:
        raise ValueError(f"venue {role} timestamp required")
    event = int(stamp) / 1000
    received = datetime.fromisoformat(source["captured_at_utc"].replace("Z", "+00:00"))
    if received.utcoffset() is None:
        raise ValueError("acquisition timezone required")
    capture = received.timestamp()
    for age in (capture - event, observed_unix - capture, observed_unix - event):
        verdict = classify_live_mark_price_freshness_v1(age_seconds=age)
        if not verdict.publishable:
            raise ValueError(verdict.reason)
    return row, event


def _index_identity(native: str) -> str:
    delivery = re.fullmatch(r"([A-Z0-9]+-[A-Z0-9]+)(?:_UM)?-[0-9]{6}", native)
    return delivery.group(1) if delivery else resolve_okx_index_ticker_inst_id_v1(native)


def resolve_okx_index_ticker_inst_id_v1(venue_native_id: str) -> str:
    """Resolve the index identity from the bound OKX contract identity."""
    from src.ops.full_core_live_path_composition_root_v1.current_productive_master_v2_runtime_cycle_v1 import (
        resolve_index_ticker_inst_id_v1,
    )

    native = str(venue_native_id or "").strip()
    xperp = _OKX_USD_XPERP.fullmatch(native)
    if xperp is not None:
        return xperp.group(1)
    return resolve_index_ticker_inst_id_v1(native)


def extract_index_px_from_okx_index_tickers_v1(
    payload: Mapping[str, Any] | None, *, venue_native_id: str
) -> float | None:
    """Bind an XPERP index response to its explicit underlying identity."""
    from src.ops.full_core_live_path_composition_root_v1.current_productive_master_v2_runtime_cycle_v1 import (
        extract_index_px_from_index_tickers_payload_v1,
    )

    native = str(venue_native_id or "").strip()
    index_inst = resolve_okx_index_ticker_inst_id_v1(native)
    return extract_index_px_from_index_tickers_payload_v1(payload, wanted=index_inst)


def build_cmc_mark_provenance_from_okx_mark_price_payload_v1(
    *,
    mark_price_payload: Mapping[str, Any],
    venue_native_id: str,
    index_from_index_tickers: Mapping[str, Any] | None = None,
    index_from_ticker: Mapping[str, Any] | None = None,
    mark_acquired_at_utc: str = "",
    index_acquired_at_utc: str = "",
    ticker_acquired_at_utc: str = "",
    slot3_demo_bound=None,
) -> ProductiveCycleCanonicalPriceProvenanceV1:
    """Resolve mark/index from OKX-shaped payloads with independent provenance."""

    from src.ops.full_core_live_path_composition_root_v1.current_productive_master_v2_runtime_cycle_v1 import (
        extract_mark_and_index_from_payload_v1,
        extract_ticker_fields_v1,
        resolve_index_px_primary_secondary_tertiary_v1,
    )

    native = str(venue_native_id or "").strip()
    if not native:
        raise ProductiveCanonicalPriceProvenanceError("VENUE_NATIVE_ID_REQUIRED")
    mark_px, index_from_mark = extract_mark_and_index_from_payload_v1(
        mark_price_payload, native_id=native
    )
    if mark_px is None:
        raise ProductiveCanonicalPriceProvenanceError("CMC_MARK_MISSING_FAIL_CLOSED")
    # Reject a supplied boolean even when a lower-priority source is present.
    for candidate in (mark_price_payload, index_from_ticker):
        if not isinstance(candidate, Mapping) or not isinstance(candidate.get("data"), list):
            continue
        if any(
            isinstance(row, Mapping)
            and row.get("instId") == native
            and isinstance(row.get("idxPx"), bool)
            for row in candidate.get("data") or ()
        ):
            raise ProductiveCanonicalPriceProvenanceError("INDEX_PX_BOOLEAN_FORBIDDEN")
        if index_from_mark is not None:
            break
    if slot3_demo_bound is not None:
        from src.ops.slot3_demo_dated_future_v1 import ranked_delivery_v1
        from src.ops.full_core_live_path_composition_root_v1.current_productive_master_v2_runtime_cycle_v1 import (
            extract_index_px_from_index_tickers_payload_v1,
        )

        if not ranked_delivery_v1(slot3_demo_bound) or slot3_demo_bound.venue_native_id != native:
            raise ProductiveCanonicalPriceProvenanceError("SLOT3_DEMO_DELIVERY_INDEX_SCOPE_INVALID")
        wanted = native.split("-")[0] + "-USD"
        index_rows = (index_from_index_tickers or {}).get("data", [])
        if (
            len(index_rows) != 1
            or index_rows[0].get("instId") != wanted
            or index_from_index_tickers.get("code") != "0"
        ):
            raise ProductiveCanonicalPriceProvenanceError("SLOT3_DEMO_DELIVERY_INDEX_REQUIRED")
        index_from_index = extract_index_px_from_index_tickers_payload_v1(
            index_from_index_tickers, wanted=wanted
        )
    else:
        index_from_index = extract_index_px_from_okx_index_tickers_v1(
            index_from_index_tickers, venue_native_id=native
        )
    index_from_ticker_px = None
    if index_from_ticker is not None:
        _bid, _ask, _vol, index_from_ticker_px = extract_ticker_fields_v1(
            index_from_ticker, native_id=native
        )
    index_px = resolve_index_px_primary_secondary_tertiary_v1(
        index_from_mark=index_from_mark,
        index_from_ticker=index_from_ticker_px,
        index_from_index_tickers=index_from_index,
    )
    if index_px is None:
        raise ProductiveCanonicalPriceProvenanceError("INDEX_PX_MISSING_FAIL_CLOSED")
    if index_from_mark is not None:
        index_source = INDEX_SOURCE_OKX_MARK_IDX_PX
        index_clock = "null"
    elif index_from_ticker_px is not None:
        index_source = INDEX_SOURCE_OKX_TICKER_IDX_PX
        assert index_from_ticker is not None
        index_clock = price_clock_json_v1(index_from_ticker, ticker_acquired_at_utc)
    else:
        index_source = INDEX_SOURCE_OKX_INDEX_TICKERS
        assert index_from_index_tickers is not None
        index_clock = price_clock_json_v1(index_from_index_tickers, index_acquired_at_utc)
    return ProductiveCycleCanonicalPriceProvenanceV1(
        mark_price_class=PRICE_CLASS_CMC_MARK,
        mark_source=MARK_SOURCE_OKX_PUBLIC_MARK_PAYLOAD,
        mark_px=float(mark_px),
        index_price_class=PRICE_CLASS_INDEX,
        index_source=index_source,
        index_px=float(index_px),
        venue_native_id=native,
        mark_finalization_state=FINALIZATION_CURRENT,
        mark_temporal_class=TEMPORAL_DERIVED_CURRENT,
        index_temporal_class=TEMPORAL_DERIVED_CURRENT,
        mark_clock_json=price_clock_json_v1(mark_price_payload, mark_acquired_at_utc),
        index_clock_json=index_clock,
    )


def build_provenance_from_resolved_cmc_mark_and_index_v1(
    *,
    venue_native_id: str,
    mark_px: float,
    index_px: float,
    mark_source: str = MARK_SOURCE_OKX_PUBLIC_MARK_PAYLOAD,
    index_source: str,
) -> ProductiveCycleCanonicalPriceProvenanceV1:
    """Bind already-resolved mark/index scalars with explicit source classes (fail-closed)."""

    native = str(venue_native_id or "").strip()
    if not native:
        raise ProductiveCanonicalPriceProvenanceError("VENUE_NATIVE_ID_REQUIRED")
    if (
        isinstance(mark_px, bool)
        or isinstance(index_px, bool)
        or float(mark_px) <= 0
        or float(index_px) <= 0
    ):
        raise ProductiveCanonicalPriceProvenanceError("NONPOSITIVE_PRICE_FORBIDDEN")
    if mark_source in FORBIDDEN_MARK_SOURCES:
        raise ProductiveCanonicalPriceProvenanceError("CMC_MARK_SOURCE_FORBIDDEN")
    if (
        str(mark_source) == MARK_SOURCE_OKX_PUBLIC_MARK_PAYLOAD
        and str(index_source) == INDEX_SOURCE_EXPLICIT_TEST_FIXTURE
    ):
        raise ProductiveCanonicalPriceProvenanceError(
            "SYNTHETIC_INDEX_OKX_MARK_SOURCE_COLLAPSE_FORBIDDEN"
        )
    return ProductiveCycleCanonicalPriceProvenanceV1(
        mark_price_class=PRICE_CLASS_CMC_MARK,
        mark_source=str(mark_source),
        mark_px=float(mark_px),
        index_price_class=PRICE_CLASS_INDEX,
        index_source=str(index_source),
        index_px=float(index_px),
        venue_native_id=native,
        mark_finalization_state=FINALIZATION_CURRENT,
        mark_temporal_class=TEMPORAL_DERIVED_CURRENT,
        index_temporal_class=TEMPORAL_DERIVED_CURRENT,
    )


def build_explicit_test_fixture_price_provenance_v1(
    *,
    venue_native_id: str,
    mark_px: float,
    index_px: float,
) -> ProductiveCycleCanonicalPriceProvenanceV1:
    """Explicit provenance for PRE_EXTERNAL tests (not candle-derived)."""

    native = str(venue_native_id or "").strip()
    if not native:
        raise ProductiveCanonicalPriceProvenanceError("VENUE_NATIVE_ID_REQUIRED")
    if (
        isinstance(mark_px, bool)
        or isinstance(index_px, bool)
        or float(mark_px) <= 0
        or float(index_px) <= 0
    ):
        raise ProductiveCanonicalPriceProvenanceError("NONPOSITIVE_PRICE_FORBIDDEN")
    return ProductiveCycleCanonicalPriceProvenanceV1(
        mark_price_class=PRICE_CLASS_CMC_MARK,
        mark_source=MARK_SOURCE_EXPLICIT_SYNTHETIC_FIXTURE,
        mark_px=float(mark_px),
        index_price_class=PRICE_CLASS_INDEX,
        index_source=INDEX_SOURCE_EXPLICIT_TEST_FIXTURE,
        index_px=float(index_px),
        venue_native_id=native,
        mark_finalization_state=FINALIZATION_CURRENT,
        mark_temporal_class=TEMPORAL_DERIVED_CURRENT,
        index_temporal_class=TEMPORAL_DERIVED_CURRENT,
    )


def build_provenance_from_governed_synthetic_close_mark_and_index_v1(
    *,
    venue_native_id: str,
    mark_px: float,
    index_px: float,
) -> ProductiveCycleCanonicalPriceProvenanceV1:
    """Truthful provenance for governed synthetic close-chain marks (offline paths)."""

    return build_provenance_from_resolved_cmc_mark_and_index_v1(
        venue_native_id=venue_native_id,
        mark_px=mark_px,
        index_px=index_px,
        mark_source=MARK_SOURCE_EXPLICIT_SYNTHETIC_FIXTURE,
        index_source=INDEX_SOURCE_EXPLICIT_TEST_FIXTURE,
    )


__all__ = [
    "FINALIZATION_CURRENT",
    "FORBIDDEN_MARK_SOURCES",
    "INDEX_SOURCE_EXPLICIT_TEST_FIXTURE",
    "INDEX_SOURCE_OKX_INDEX_TICKERS",
    "INDEX_SOURCE_OKX_MARK_IDX_PX",
    "INDEX_SOURCE_OKX_TICKER_IDX_PX",
    "MARK_SOURCE_CAP24_MARK_SIDECAR",
    "MARK_SOURCE_EXPLICIT_SYNTHETIC_FIXTURE",
    "MARK_SOURCE_OKX_PUBLIC_MARK_PAYLOAD",
    "PRICE_CLASS_CMC_MARK",
    "PRICE_CLASS_INDEX",
    "ProductiveCanonicalPriceProvenanceError",
    "ProductiveCycleCanonicalPriceProvenanceV1",
    "build_cmc_mark_provenance_from_okx_mark_price_payload_v1",
    "build_explicit_test_fixture_price_provenance_v1",
    "build_provenance_from_governed_synthetic_close_mark_and_index_v1",
    "build_provenance_from_resolved_cmc_mark_and_index_v1",
    "extract_index_px_from_okx_index_tickers_v1",
    "price_clock_json_v1",
    "resolve_okx_index_ticker_inst_id_v1",
]
