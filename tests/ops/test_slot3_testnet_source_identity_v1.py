"""Slot 3 demo identity collisions, using synthetic data and the original consumers."""

from dataclasses import asdict, replace
from uuid import UUID

import pytest

from src.ops import btc_demo_runtime_v1 as runtime_module
from src.ops.full_core_live_path_composition_root_v1 import (
    capital_admission_v1 as capital,
    fresh_pretrade_runtime_get_v1 as fresh,
)
from src.ops.full_core_live_path_composition_root_v1.current_productive_n1_venue_quantity_limit_admission_v1 import (
    capture_venue_quantity_source_v1,
)
from src.ops.governed_productive_account_equity_authority_producer_v1.current_productive_29p_risk_capital_model_v1 import (
    PRODUCER_IDENTITY,
)
from src.ops.portfolio_capital_reservation_budget_v1.durable_store_v1 import canonical, digest
from tests.ops.test_btc_demo_bounded_host_v1 import (
    demo_entry as demo_entry,
    no_network as no_network,
    runtime_case as runtime_case,
    synthetic_active_post_safety_v1 as synthetic_active_post_safety_v1,
    test_net_reversal_funding_age_through_booking as exercise_funding_age,
)

# UUID from the third market card of the original offline failure.
MARKET_UUID = "111c03cd02244913b849e26148dcd566"
CYCLE = "demo:market:" + MARKET_UUID + ":LANE_3"
EPOCH = "2026-11-22T08:59:10.305000Z"


@pytest.mark.parametrize("age", [119, 121])
def test_original_entry_uuid_does_not_preempt_the_funding_age_check(runtime_case, monkeypatch, age):
    values = iter(
        UUID(hex=value)
        for value in (
            "1f3e1ee3725549faa738e9d6556796cd",
            "f52546b333c148d6ba2d3fd87ed11aff",
            MARKET_UUID,
        )
    )
    generate = runtime_module.uuid4

    def next_market_id():
        return next(values, None) or generate()

    monkeypatch.setattr(runtime_module, "uuid4", next_market_id)
    exercise_funding_age(runtime_case, monkeypatch, age)
    assert next(values, None) is None


def source(cycle=CYCLE, *, private=False):
    return fresh.Slot3DemoQuantityGetV1(
        get_performed=True,
        method="GET",
        endpoint=fresh.ENDPOINT_ACCOUNT_MAX_SIZE if private else fresh.ENDPOINT_PUBLIC_INSTRUMENTS,
        auth_header_sent=private,
        http_status=200,
        payload={"code": "0", "data": [{"instId": "TEST-FUTURE"}]},
        transport_class="OKX_EEA_DEMO_READ_ONLY_GET",
        venue_live_contact=True,
        historical_reuse=False,
        error_class="",
        pretrade_decision_id=canonical(dict(cycle_id=cycle, decision_epoch=EPOCH)),
        acquired_at_utc=EPOCH,
    )


def capture(row, env="TESTNET", expected=None):
    private = row.auth_header_sent
    return capture_venue_quantity_source_v1(
        results={"max_size" if private else "instruments": row},
        item_id="MAX_AVAILABLE" if private else "MAX_SIZE",
        acquisition_decision_id=row.pretrade_decision_id if expected is None else expected,
        execution_environment=env,
    )


@pytest.mark.parametrize("private", [False, True])
@pytest.mark.parametrize("cycle", [CYCLE, "n1-occupied:" + "6148" + "a" * 60])
def test_slot3_keeps_the_exact_id_and_checks_other_provenance(cycle, private):
    row = source(cycle, private=private)
    assert fresh.contains_fixture_or_historical_marker_v1(row.pretrade_decision_id)
    assert capture(row).acquisition_decision_id == row.pretrade_decision_id
    generic = fresh.FreshPretradeGetTransportResultV1(**asdict(row))
    assert asdict(row) == asdict(generic)
    for invalid in (
        generic,
        replace(row, historical_reuse=True),
        replace(row, transport_class="OTHER"),
        replace(row, endpoint=row.endpoint + "?label=6148"),
        replace(row, method="POST"),
        replace(row, get_performed=False),
        replace(row, venue_live_contact=False),
        replace(row, pretrade_decision_id=row.pretrade_decision_id + " "),
    ):
        with pytest.raises(ValueError, match="VENUE_QUANTITY_SOURCE_NOT_TRUSTED"):
            capture(invalid)
    with pytest.raises(ValueError, match="VENUE_QUANTITY_SOURCE_NOT_TRUSTED"):
        capture(
            replace(row, transport_class=fresh.TRANSPORT_CLASS_PRODUCTIVE_READ_ONLY_GET), "LIVE"
        )
    with pytest.raises(ValueError, match="VENUE_QUANTITY_ACQUISITION_MISMATCH"):
        capture(row, expected="other")


@pytest.mark.parametrize(
    "cycle",
    [
        *(CYCLE.replace("LANE_3", f"LANE_{slot}") for slot in (1, 2, 4, 5)),
        *(
            label + ":" + CYCLE
            for label in ("6148", "fixture", "replay", "historical", "Z2AR", "Z2V")
        ),
        CYCLE.replace(MARKET_UUID, "6148"),
        CYCLE.replace("4913", "5913"),
        "n1-occupied:" + "6148" + "b" * 59,
        "6148",
    ],
)
def test_foreign_or_unstructured_ids_keep_all_markers(cycle):
    with pytest.raises(ValueError, match="VENUE_QUANTITY_SOURCE_NOT_TRUSTED"):
        capture(source(cycle))


def test_only_canonical_demo_contexts_can_separate_the_marker():
    row = source()
    original = row.pretrade_decision_id
    for candidate in (
        original.replace("2026-11", "2026-13"),
        original.replace("000Z", "000"),
        original.replace('{"cycle_id":', '{"cycle_id":"replay","cycle_id":'),
        original.replace("{", '{"extra":"historical",'),
        "6148",
        "invalid:6148",
    ):
        with pytest.raises(ValueError, match="VENUE_QUANTITY_SOURCE_NOT_TRUSTED"):
            capture(replace(row, pretrade_decision_id=candidate))


def test_slot3_source_hash_is_not_a_label_or_capital_authority():
    packet = dict(schema="btc_demo_entry_sources.v1", sequence=1611)
    checksum = digest(packet)
    assert "6148" in checksum
    claim = capital.Slot3DemoEntryCapitalClaimV1(
        source_class=capital.CAPITAL_SOURCE_OBSERVED_VENUE,
        account_identity="demo-account",
        instrument_id="TEST-FUTURE",
        observed_capital_raw="25",
        observed_field_name=PRODUCER_IDENTITY,
        evidence_class=capital.EVIDENCE_CLASS_TESTNET_TYPED,
        execution_environment="TESTNET",
        evidence_id=checksum,
    )

    def assess(value, context=capital.ADMISSION_CONTEXT_TESTNET):
        return capital.evaluate_capital_admission_v1(
            claim=value,
            expected_account_identity=claim.account_identity,
            expected_instrument_id=claim.instrument_id,
            admission_context=context,
        )

    admitted = assess(claim)
    assert admitted.evidence_status == "TRUSTED_PRESENT" and not admitted.risk_admissible
    assert claim.evidence_id == checksum
    for invalid in (
        capital.CapitalAdmissionClaimV1(**asdict(claim)),
        replace(claim, evidence_id=checksum[:-1]),
        replace(claim, evidence_id=checksum + "a"),
        replace(claim, evidence_id="historical-" + checksum),
        replace(claim, account_identity="demo-6148"),
        replace(claim, instrument_id="REPLAY"),
        replace(claim, source_class="FIXTURE"),
    ):
        assert assess(invalid).evidence_status == "STALE"
    assert assess(replace(claim, account_identity="foreign")).evidence_status != "TRUSTED_PRESENT"
    live = replace(
        claim, execution_environment="LIVE", evidence_class=capital.EVIDENCE_CLASS_LIVE_TYPED
    )
    assert assess(live, capital.ADMISSION_CONTEXT_LIVE).evidence_status == "STALE"
