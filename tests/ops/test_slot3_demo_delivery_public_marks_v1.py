"""Public mark facts reach the ranked delivery reservation and survive owner readback."""

from dataclasses import replace
from hashlib import sha256
import json
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from src.ops.peak_trade_public_market_data_runtime_v1 import rest_recovery_v1
from src.ops.portfolio_capital_reservation_budget_v1 import absolute_movement_cost_v1 as movement
from src.ops.slot3_demo_dated_future_v1 import delivery_public_mark_ref_v1
from tests.ops.test_btc_demo_entry_submit_v1 import entry_send, no_network
from tests.ops.test_slot3_demo_delivery_submit_v1 import demo_entry as delivery_entry
from tests.ops.test_slot3_demo_ranked_binding_v1 import prepared


@pytest.fixture
def demo_entry(delivery_entry, tmp_path, monkeypatch):
    host, decision, reads, raw, instant, payloads = delivery_entry
    native = host.budget.bound.venue_native_id
    rows = [
        [m.event_timestamp, *([m.mark_px] * 4), "1"] for m in reversed(raw.finalized_pt1m_marks)
    ]
    payload = {"code": "0", "data": rows}
    transport = movement.FullCoreProductiveReadOnlyGetTransportV1(execution_environment="TESTNET")

    def get(*, endpoint, auth_required, pretrade_decision_id, get_cache_policy):
        request = urlsplit(endpoint)
        assert not auth_required
        assert request.path == rest_recovery_v1.MARK_HISTORY_CANDLES_PATH
        assert parse_qs(request.query) == {"instId": [native], "bar": ["1m"], "limit": ["100"]}
        return SimpleNamespace(
            method="GET",
            endpoint=endpoint,
            get_performed=True,
            http_status=200,
            error_class="",
            auth_header_sent=False,
            historical_reuse=False,
            venue_live_contact=True,
            pretrade_decision_id=pretrade_decision_id,
            acquired_at_utc=instant.isoformat(),
            body_sha256=sha256(json.dumps(payload).encode()).hexdigest(),
            payload=payload,
        )

    monkeypatch.setattr(transport, "get", get)
    monkeypatch.setattr(rest_recovery_v1, "time", SimpleNamespace(time=instant.timestamp))
    monkeypatch.setattr(movement.cost, "utc_now_iso_v1", instant.isoformat)
    source = movement.EntryPublicMarkSourceV1(tmp_path / "marks", transport)
    return host, decision, reads, source, instant, payloads


def test_delivery_facts_bound_to_original_selection(entry_send):
    case = entry_send
    bound = case.host.budget.bound
    sizing = case.host.budget.owner._sizing_bindings[case.rid]
    opening = movement.cost.EntryExecutionCostObservationV1.from_dict_v1(
        json.loads(sizing.entry_cost_binding.observation_json)
    )
    ref = delivery_public_mark_ref_v1(bound, opening)
    assert (ref.venue_native_id, ref.settlement_asset) == ("BTC-USD_UM-270326", "USD")
    facts = json.loads(
        json.loads(sizing.absolute_movement_cost_binding.observation_json)[
            "original_public_facts_json"
        ]
    )
    assert len(facts) == 61
    assert all(f["instrument"] == ref.to_dict() for f in facts.values())
    private = json.loads(opening.sources_json)
    private["instruments"]["auth_header_sent"] = False
    with pytest.raises(ValueError, match="PRIVATE_DELIVERY_SOURCE_REQUIRED"):
        delivery_public_mark_ref_v1(bound, replace(opening, sources_json=json.dumps(private)))
    with pytest.raises(ValueError, match="RANKED_BINDING_MISMATCH"):
        delivery_public_mark_ref_v1(bound, replace(opening, account_identity="other-account"))
    live = replace(case.movement, transport=movement.FullCoreProductiveReadOnlyGetTransportV1())
    with pytest.raises(rest_recovery_v1.PublicRestRecoveryError, match="BOUND_INSTRUMENT_UNPROVEN"):
        live.observe_v1(bound=bound, opening_observation=opening)
