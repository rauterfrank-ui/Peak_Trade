"""Qualified offline OKX Europe production metadata and its original evidence references."""

from __future__ import annotations

from dataclasses import dataclass

from src.research.longer_chronological_pit_acquisition_v1.archive_root import (
    located_runtime_evidence_20260520,
)

VENUE_OKX_EUROPE = "okx_europe"
ENVIRONMENT_PRODUCTION_METADATA_OFFLINE = "production_metadata_offline_binding"
VALIDATE_ONLY_MODE = "static_schema_binding_only"

REGULATORY_ENTITY_OKX_EUROPE_MARKETS = "OKX Europe Markets Limited"
API_HOST_OKX_EEA = "https://eea.okx.com"

PRODUCTION_INSTRUMENT_ID = "ETH-USD_UM_XPERP-310404"
PRODUCTION_INSTRUMENT_TYPE = "FUTURES"
PRODUCTION_RULE_TYPE = "xperp"
PRODUCTION_UNDERLYING = "ETH"
PRODUCTION_SETTLEMENT_ASSET = "USD"
PRODUCTION_CONTRACT_SIZE_ETH = 0.1
PRODUCTION_TICK_SIZE = 0.01
PRODUCTION_LOT_SIZE = 1.0
PRODUCTION_MIN_ORDER_SIZE = 1.0
PRODUCTION_EXPIRY_DATE = "2031-04-04"

DEMO_REFERENCE_INSTRUMENT_ID = "ETH-USD_UM_XPERP-310328"
DEMO_REFERENCE_INSTRUMENT_TYPE = "FUTURES"
DEMO_REFERENCE_RULE_TYPE = "xperp"
DEMO_REFERENCE_EXPIRY_DATE = "2031-03-28"

VENUE_REPORTED_LEVERAGE_CAPABILITY = 50.0
REGULATORY_MAX_RETAIL_LEVERAGE = 10.0

QUALIFICATION_EVIDENCE_BUNDLE = str(
    located_runtime_evidence_20260520()
    / "planning/package_e_e2_inv033_okx_europe_demo_eth_instrument_qualification_bounded_read_only_no_account_no_runtime_v0_20260626T204649Z"
)
GAP_CLOSURE_EVIDENCE_BUNDLE = str(
    located_runtime_evidence_20260520()
    / "planning/package_e_e2_inv033_okx_europe_product_demo_evidence_gap_closure_bounded_read_only_no_account_no_credentials_no_runtime_v0_20260626T205436Z"
)


@dataclass(frozen=True)
class LeverageSemantics:
    """Separated leverage semantics — venue capability must not raise retail limit."""

    venue_reported_leverage_capability: float
    regulatory_retail_leverage_limit: float
    runtime_leverage: float | None
    runtime_leverage_authorized: bool


@dataclass(frozen=True)
class OkxEuropeXperpInstrumentBinding:
    venue: str
    regulatory_entity: str
    environment: str
    api_host: str
    instrument_id: str
    instrument_type: str
    rule_type: str
    underlying: str
    settlement_asset: str
    contract_size: float
    tick_size: float
    lot_size: float
    minimum_order_size: float
    expiry_date: str
    has_fixed_expiry: bool
    has_funding_mechanism: bool
    is_classic_perpetual_swap: bool
    leverage: LeverageSemantics
    demo_instrument_id: str
    demo_exact_match: bool
    demo_semantic_family_match: bool
    demo_metadata_parity: bool
    source_evidence_bundle: str
    gap_closure_evidence_bundle: str
    source_manifest_verified: bool
    validate_only_mode: str
    order_attempt_count: int
    network_call_count: int
    private_api_call_count: int
    runtime_executed: bool
    promotion_allowed: bool


def default_okx_europe_xperp_production_binding(
    *,
    source_manifest_verified: bool = True,
) -> OkxEuropeXperpInstrumentBinding:
    """Canonical offline production-metadata binding from qualification evidence."""
    return OkxEuropeXperpInstrumentBinding(
        venue=VENUE_OKX_EUROPE,
        regulatory_entity=REGULATORY_ENTITY_OKX_EUROPE_MARKETS,
        environment=ENVIRONMENT_PRODUCTION_METADATA_OFFLINE,
        api_host=API_HOST_OKX_EEA,
        instrument_id=PRODUCTION_INSTRUMENT_ID,
        instrument_type=PRODUCTION_INSTRUMENT_TYPE,
        rule_type=PRODUCTION_RULE_TYPE,
        underlying=PRODUCTION_UNDERLYING,
        settlement_asset=PRODUCTION_SETTLEMENT_ASSET,
        contract_size=PRODUCTION_CONTRACT_SIZE_ETH,
        tick_size=PRODUCTION_TICK_SIZE,
        lot_size=PRODUCTION_LOT_SIZE,
        minimum_order_size=PRODUCTION_MIN_ORDER_SIZE,
        expiry_date=PRODUCTION_EXPIRY_DATE,
        has_fixed_expiry=True,
        has_funding_mechanism=True,
        is_classic_perpetual_swap=False,
        leverage=LeverageSemantics(
            venue_reported_leverage_capability=VENUE_REPORTED_LEVERAGE_CAPABILITY,
            regulatory_retail_leverage_limit=REGULATORY_MAX_RETAIL_LEVERAGE,
            runtime_leverage=None,
            runtime_leverage_authorized=False,
        ),
        demo_instrument_id=DEMO_REFERENCE_INSTRUMENT_ID,
        demo_exact_match=False,
        demo_semantic_family_match=True,
        demo_metadata_parity=False,
        source_evidence_bundle=QUALIFICATION_EVIDENCE_BUNDLE,
        gap_closure_evidence_bundle=GAP_CLOSURE_EVIDENCE_BUNDLE,
        source_manifest_verified=source_manifest_verified,
        validate_only_mode=VALIDATE_ONLY_MODE,
        order_attempt_count=0,
        network_call_count=0,
        private_api_call_count=0,
        runtime_executed=False,
        promotion_allowed=False,
    )
