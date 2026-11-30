"""Instrument identity used by explicitly scoped mapping requests."""

from dataclasses import dataclass


@dataclass(frozen=True)
class I17ShadowInstrumentV1:
    canonical_id: str
    native_id: str
    base: str
    lane_id: str | None = None
    instrument_type: str = "FUTURES"
    settlement_currency: str = "USD"
    contract_family: str = "xperp"
